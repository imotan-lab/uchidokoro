#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""★その場で決めて直すための「材料そろえ」と「適用」★（2026-08-21）

★なぜ作ったか（運営者の指示）★
  > だから台帳をなくそうよ　その場で２AI判断で記事作成してってば。

  これは2026-08-12の運営者決定そのもの＝
    ★「人が直す」で終わる項目を作らない。順番は ①機械 → ②2AI → ③メール だけ★
  ところが品質レビューは「見つけて台帳へ積む」で止まり、
  台帳を閉じていたのは30日間ずっと対話セッション（人）だった。
  ＝★人を中継役にしていた★

★この道具の役割★
  ①機械が「その場で決められる候補」を1機種ぶん集めて、決まった形で出す（gather）
  ②2AIが決めた結果を受け取って、実際に直す（apply）

★決めるのは2AI（この道具ではない）★
  gather は候補を並べるだけ。どれを直すかは
  Claude と Codex が同じ材料を読んで決める。

★★「記事内で決まらない」は、台帳へ回す理由にならない★★
  （2026-08-22・運営者の指摘「台帳に回すなって　その場で解決しろって」）

  ★私の間違い★＝この道具を「記事の中だけを見る」作りにしたので、
  記事だけで決まらないものが**その場で台帳へ落ちた**。
  ＝人の待ち行列を作らない、という目的そのものに反していた。

  ★正しい順番★＝**①機械 → ②2AI → ③メール**（CLAUDE.md・2026-08-12の決定）
    ②は1回ではない。★その晩のうちに3回まで・回ごとに材料を増やす★
      1回目 … 記事の中だけで詰める（この道具の gather）
      2回目 … ★出典の原文を取りに行く★（collect_evidence）
      3回目 … 検索して別系統の出典を足す
    決まったら値を控える（confirmed_values・★出典に無い値は機械が弾く★）
    ★3回やって2AIが割れたものだけ★が運営者の出番（OWNER_DECISION・
    両者の言い分と根拠URLを並べてメール。2026-09-30）。

  ★この道具の役どころ★＝**1回目**（記事の中だけで決まる分）。
  ここで決まらなかったものは、★台帳ではなく2回目へ送る★。
  送り先は `collect_evidence.py --slug X --topic …` と `confirmed_values.py`。
  進み具合は `repair_journal.py` が数える（`attempt()` が3回で ESCALATED）。

★★直してよいのは「消す・言い換える」だけ★★
  ・重複した行を消す
  ・常体の文末を「です・ます」にそろえる
  ・型式名・検定番号の行を落とす
  ・時間で嘘になる語を落とす
  ★新しい数値・新しい事実は書かない★（新値発明禁止）

★★「消す」も、選び方によっては事実の判断になる★★（Codexの設計レビュー）
  「500Gと600Gが矛盾している」とき 500G だけ消せば、
  ★600G を正解扱いしたことになる★。出典を見ずにそれを決めてはいけない。
  → ★消す行に出てくる数値が、消したあとの記事にも全部残っているときだけ許す★
    （＝重複を1つにするだけ。どちらが正解かは選んでいない）

使い方:
  python scripts/decide_now.py gather --slug hokuto            材料を出す
  python scripts/decide_now.py gather --slug hokuto --json
  python scripts/decide_now.py apply --file <2AIが決めたファイル>
  python scripts/decide_now.py apply --file <…> --apply
  python scripts/decide_now.py --selftest
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "scripts"))

import local_paths as _lp            # noqa: E402
import safe_json as _sj              # noqa: E402
import find_duplicate_prose as _fdp  # noqa: E402
import fix_plain_style as _fps       # noqa: E402
import strip_model_code as _smc      # noqa: E402

DETAILS = os.path.join(BASE, "assets", "data", "machine-details")
SCHEMA = "decide-now/v1"

# ★★種類の名簿は「扱ってよいもの」ではない★★（2026-08-22・運営者の指摘）
#   > いやいやいや　だから機械的にやらずに２AIで判断して結論を出すようにしてよ
#
#   ★直す前の間違い★＝ここに「重複・文体・型式名・時制」と書いて、
#   **それ以外は扱わない**ことにしていた。＝先に型を決めておくやり方で、
#   「機械的にやらない」の逆だった（何度も指摘されている型）。
#
#   ★いまの役★＝機械が**先に気づけたものに付ける札**でしかない。
#   2AIはこの札に縛られず、記事そのものを読んで決める。
#   ★手がかりは網羅ではない★＝ここに出ないものも直してよい。
HINT_KINDS = ("重複", "文体", "型式名", "時制")
# ★数え上げに入れない手がかり★＝行ごとに出るので件数が大きくなり、
#   `counts` の意味が変わってしまう（`counts` は「直せる候補の数」）。

# ★★守るのは「型」ではなく「変更そのものの性質」★★
#   （Codexの線引きもこちらだった）
#   1. 新しい事実・新しい数値を書かない（消す・言い換えるだけ）
#   2. 数値が変わる言い換えは受け取らない
#   3. 消して数値が記事から無くなるなら受け取らない（＝どちらが正解かを選ばない）
#   4. 判断者は2つ以上
#   5. 記事の指紋を照合（見つけたときから変わっていたらやり直し）
#   6. 直したあと、その文が消えたことを機械が確かめられる（recheck の text_gone）
#   ★この6つを満たすなら、何を直すかは2AIが決める★


_SLUG_OK = None


_CHECKER_KEYS = ("good", "caution", "excellent", "ceiling", "limit", "target",
                 "note", "byRate", "suru", "suruMax", "cycle", "unit", "_disabled")


def checker_lines(ck) -> list:
    """★チェッカーの線を、区切りごとに2AIへ渡す形にする★（2026-10-02）

    ★直す前は区切りの名前と最大値だけ★を渡していたので、記事とチェッカーの
    食い違い（狙い目・天井・注記）を2AIが見つけられなかった。
    線は modeData の中にある機種と、checker の直下にある機種がある（両方見る）。
    """
    ck = ck if isinstance(ck, dict) else {}
    md_all = ck.get("modeData") if isinstance(ck.get("modeData"), dict) else {}
    out = []
    for md in (ck.get("modes") or []):
        if not isinstance(md, dict):
            continue
        key = md.get("key")
        conf = md_all.get(key) if isinstance(md_all.get(key), dict) else (
            ck.get(key) if isinstance(ck.get(key), dict) else {})
        row = {"key": key, "label": md.get("label"), "max": md.get("max")}
        for k in _CHECKER_KEYS:
            if k in conf:
                row[k] = conf[k]
            elif k in md:
                row[k] = md[k]
        out.append(row)
    return out


def _check_slug(slug: str) -> str:
    """★置き場の外を指せないようにする★（2026-08-27・Codexの指摘18）

    ★直す前は検査が無かった★ので、slug に `../` や絶対パスを書けば
    記事データの置き場の外のJSONを書き換えられた（実際に再現した）。
    ★機種のslugは英小文字・数字・下線だけ★なので、それ以外は断る。
    """
    global _SLUG_OK
    if _SLUG_OK is None:
        import re as _re
        # ★末尾の改行まで通さない★（`$` は改行の手前にも当たる）
        _SLUG_OK = _re.compile(r"[a-z0-9_]+\Z")
    s = str(slug or "")
    if not _SLUG_OK.fullmatch(s):
        raise ValueError(f"機種の名前として使えない文字が入っています: {s[:40]!r}")
    return s


def _detail(slug: str):
    slug = _check_slug(slug)
    p = os.path.join(DETAILS, slug + ".json")
    if not os.path.isfile(p):
        return None
    return _sj.read_json(p, expect=dict)


def _pochi_rates(slug: str, path: str = "") -> dict:
    """★ポチポチくん（setting.html）がその機種で使う確率★（2026-09-18・台帳#698）

    ★何のためか★＝読者が設定を推測するときに**実際に使う数値**。
    記事の本文と食い違っていたら、それは★外部の出典を見なくても分かる★食い違い。

    ★読むだけ・決めない★／★無い機種は空を返す★（Aタイプ以外は入っていない）。
    ★分数はそのまま文字で返す★＝計算して新しい数字を作らない。

    ★`path` は試験のためだけ★＝本物の機種の中身を合否にすると、
    その機種を直した日に**守りを1行も壊していないのに赤くなる**（罠㉙）。
    本番は既定の `setting.html` を読む。

    ★★切り出しは `extract_setting_rates.extract_rates` に任せる★★
    （2026-09-18・Codexの指摘）＝★自分で正規表現を書かない★。
    ★直す前に残っていた混入の道★＝
      ①`MACHINE_CONFIGS` の中に限定せず、ファイル全体から最初の区画を探していた
      ②最後の機種は対応する波括弧ではなく**固定4000文字**で切っていた
      ③読めない書き方のとき、例外ではなく静かに空を返していた
    あちらは `MACHINE_CONFIGS` を見つけて**波括弧を数えて**切るので、
    ★別の機種・別のJSの数値がこの機種のものとして2AIへ渡らない★。
    """
    import extract_setting_rates as _esr
    p = str(path or "") or os.path.join(BASE, "setting.html")
    if not os.path.isfile(p):
        return {}
    with open(p, encoding="utf-8") as f:
        src = f.read()
    got = {k: dict(v) for k, v in
           (_esr.extract_rates(src).get(slug) or {}).items()}
    # ★その機種の区画そのものは在るか★（注記の取り出しにも使う）
    block = ""
    m = re.search(r"const MACHINE_CONFIGS\s*=\s*\{", src)
    if m:
        body, _ = _esr._find_block(src, m.end() - 1)
        mm = re.search(r"(?m)^\s*" + re.escape(slug) + r"\s*:\s*\{", body)
        if mm:
            block, _ = _esr._find_block(body, mm.end() - 1)
    if not got:
        # ★★「そもそも無い」と「在るのに読めない」を分ける★★
        #   （2026-09-18・Codexの指摘）★直す前はどちらも空を返していた★ので、
        #   書き方が変わって読めなくなっても、
        #   ★#698 以前の「渡していない状態」へ静かに戻れた★。
        #   ★無い機種は101件ある★ので、無いこと自体は異常ではない。
        return {"_unreadable": slug} if block else {}
    if block:
        note = re.search(r"note:\s*'([^']*)'", block)
        if note:
            got["_note"] = note.group(1)
    return got


def gather(slug: str) -> dict:
    """1機種ぶんの材料を集める（★決めない・直さない★）。

    ★★渡すのは記事そのもの★★（2026-08-22・運営者の指摘）
      機械が挙げる手がかりは**網羅ではない**。2AIは記事の全文を読んで、
      手がかりに無いものも含めて自分で見つけて結論を出す。
      ここが「候補の一覧だけ」を渡す作りだと、
      ★機械が気づけた型しか直らない★＝先に型を決めているのと同じになる。
    """
    out = {"slug": slug, "schema_version": SCHEMA,
           "hints": [], "candidates": []}
    d = _detail(slug)
    if not isinstance(d, dict):
        out["problems"] = ["記事データがありません"]
        return out

    # ★★記事の全文★★（2AIが読む本体。手がかりはこの下の「おまけ」）
    out["article"] = {
        "name": d.get("name") or slug,
        "sections": [
            {"title": sec.get("title") or "",
             "type": sec.get("type") or "",
             "body": [x for x in (sec.get("body") or [])
                      if isinstance(x, str)],
             "notes": [t.get("note") for t in (sec.get("tables") or [])
                       if isinstance(t, dict) and t.get("note")],
             # ★★表の中身も渡す★★（2026-11-10・運営者「更新されないページ他にもないの？」）
             #   ★直す前は見出し・本文・注記だけ★＝基本スペックの表や設定示唆の表の数字は、
             #   毎朝の点検（STEP 1-Q）で2AIに一度も読まれていなかった（旧形式120機種中103機種に表がある）。
             #   セルを直すときの名指し（where）は `sections[i].tables[j].rows[k][c]` で、この並びと同じ。
             "tables": [{"label": t.get("label") or "", "headers": list(t.get("headers") or []),
                         "rows": [list(r) for r in (t.get("rows") or []) if isinstance(r, list)]}
                        for t in (sec.get("tables") or []) if isinstance(t, dict)],
             # ★設定示唆の表（type=settei）は節の rows に札（{"text","badge"}）で入っている★
             # ★札（{"trigger","hint"}）の形は別の鍵で渡す★（2026-12-05・Codexの指摘＝直す前はこの形の札が
             #   0行になり、2AIが札を読めなかった）。ri は名指し sections[i].rows[ri] の番号
             "cards": [{"ri": ri, "trigger": r.get("trigger"), "hint": r.get("hint")}
                       for ri, r in enumerate(sec.get("rows") or []) if isinstance(r, dict)],
             "rows": [list(r) for r in (sec.get("rows") or []) if isinstance(r, list)]}
            for sec in (d.get("sections") or []) if isinstance(sec, dict)
        ],
        # ★★節の外にも読者が読むものがある★★（2026-08-27・台帳#487）
        #   ★渡していなかったせいで起きたこと★＝
        #   2AIは「基本情報表と本文で用語が食い違う」と気づけず、
        #   気づいても直す口が無いので**永久に台帳へ落ちていた**。
        "factTable": [list(r) for r in (d.get("factTable") or [])
                      if isinstance(r, (list, tuple))],
        "summaryBoxes": [dict(b) for b in (d.get("summaryBoxes") or [])
                         if isinstance(b, dict)],
        "lead": d.get("lead") if isinstance(d.get("lead"), str) else "",
    }
    # ★★機種データも渡す★★（2026-08-22・実データで穴が出た）
    #   ★渡していなかったせいで起きたこと★＝
    #   goji_eva の「当サイトの狙い目」に何ゲームから狙うかが書いておらず、
    #   2AIは「外部の出典が要る」と結論して**台帳へ落とした**。
    #   ところが machines.json には
    #     strategy: 等価640G〜（状況不問） / リセット時360G〜
    #   と★サイト自身の狙い目が既に載っていた★。
    #   ＝外部など要らない、サイト内で閉じた食い違いだった。
    #   ★記事データだけを見せると、サイトが自分で持っている答えに気づけない★
    out["machine"] = {}
    try:
        rows = _sj.read_rows(os.path.join(BASE, "assets", "data",
                                          "machines.json"))
        m = next((x for x in rows if x.get("slug") == slug), None)
        if m:
            ck = m.get("checker") or {}
            out["machine"] = {
                "name": m.get("name"),
                "info": m.get("info"),
                # ★一覧・トップページに出ている、この機種の狙い目★
                "strategy": m.get("strategy"),
                "seo_title": (m.get("seo") or {}).get("title"),
                # ★交換率ごとの狙い目の文★（機種ページの箱に出る）
                "strategyByRate": m.get("strategyByRate"),
                # ★チェッカーの線★（読者が実際に押して見る数値・2026-10-02）
                "checker_modes": checker_lines(ck),
            }
    except Exception as e:                                   # noqa: BLE001
        out.setdefault("problems", []).append(
            f"機種データを読めません: {type(e).__name__}")

    # ★★ポチポチくんが使う数値も渡す★★（2026-09-18・台帳#698）
    #   ★渡していなかったせいで起きたこと★＝
    #   ファンキージャグラー2の記事に、ぶどう確率が2通り書かれていた
    #   （本文「設定1で1/5.94、設定6で1/5.67」／
    #     噂欄「公式の解析値（設定1：1/6.33〜設定6：1/6.09）」）。
    #   2AIは「どの出典にも載っていないので決められない」と結論し、
    #   ★台帳へ落ちた★。ところがポチポチくんには
    #     grape: {1:1/5.94, ... 6:1/5.67}
    #   と★読者が実際に使う値★が入っていて、本文と一致していた。
    #   ＝外部の出典など要らない、サイト内で閉じた食い違いだった。
    #   ★goji_eva（machines.json を渡していなかった件）と同じ形で3件目★
    out["counter"] = {}
    try:
        _ct = _pochi_rates(slug)
        if _ct.get("_unreadable"):
            # ★★静かに「渡していない状態」へ戻さない★★（2026-09-18）
            out.setdefault("problems", []).append(
                "ポチポチくんにこの機種の区画はありますが、確率を読めません"
                "（書き方が変わった可能性。★記事との食い違いに気づけません★）")
        else:
            out["counter"] = _ct
    except Exception as e:                                   # noqa: BLE001
        out.setdefault("problems", []).append(
            f"ポチポチくんの数値を読めません: {type(e).__name__}")

    out["how_to_decide"] = (
        "★記事データ・機種データ・ポチポチくんの数値を読んでください★。"
        "ポチポチくんの数値は**読者が実際に設定推測に使う値**なので、"
        "記事の本文がそれと違う数値を書いていたら、"
        "★それは外部の出典を見なくても分かる食い違いです★。"
        "『当サイトの狙い目』のような節は、機種データの strategy や "
        "チェッカーの区切りと食い違っていることがあります"
        "（★それは外部の出典を見なくても分かる食い違いです★）。"
        "★手がかりは網羅ではありません★。記事の全文を読んで、"
        "手がかりに無い食い違い・重複・言い回しの問題も自分で見つけてください。"
        "決めてよいのは『消す』『意味を変えずに言い換える』だけです。"
        "★新しい数値・新しい事実は書かないでください★。"
        "数字が食い違っているとき、片方を消すのは"
        "『もう片方が正解だ』と決めたのと同じなので、出典を見ずにやらないでください"
        "（機械も受け取りません）。"
        # ★★ただし「サイトの中で閉じた食い違い」は別★★
        #   （2026-09-18・Codexの指摘／台帳#698）
        #   ★直す前は、この2文が矛盾していた★＝
        #   すぐ上で「カウンターとの食い違いは外部の出典を見なくても分かる」と
        #   言いながら、ここで「出典を見ずにやるな」と言っていたので、
        #   ★2AIがまた保留する余地が残っていた★（実際に保留された）。
        "★例外＝読者が実際に使う値（ポチポチくんの確率）と食い違っている時★は、"
        "外部の出典は要りません。読者が押して使う値のほうが、"
        "そのサイトで実際に効いている値だからです。"
        "消す数値は numbers_removed に1つずつ理由つきで名指ししてください"
        "（★理由は「誤りだ」と断定せず、"
        "「裏付けを確認できず、読者が使う値とも違う」のように書く★）。"
    )

    # ① 同じ判断を2度読ませている候補（★どちらを消すかは決めない★）
    for g in _fdp.scan(_fdp.DEFAULT_SECTIONS, 0.62, slug):
        for pr in g.get("pairs") or []:
            out["candidates"].append({
                "kind": "重複", "section": g["section"],
                "ratio": pr["ratio"], "a": pr["a"], "b": pr["b"],
                "decide": "どちらか一方を消すなら、その行を逐語で drop に書く。"
                          "★情報を包含する側を残す★（箇条書きか散文かは関係ない）。"
                          "片方にしか無い情報があれば消さない。",
            })

    # ② 常体の文末（★書き換える対がある形だけ★）
    for where, old, new, title in _fps.plan_for(d):
        out["candidates"].append({
            "kind": "文体", "section": title,
            "before": old, "after": new,
            "decide": "文末の丁寧さだけが変わる。中身が変わらないなら apply でよい。",
        })

    # ③ 型式名・検定番号（★記事には書かない★という決まり）
    pl = _smc.plan_for(d)
    for _si, _bi, line in pl["drop_body"]:
        out["candidates"].append({
            "kind": "型式名", "section": "", "drop": line,
            "decide": "記事には書かない決まり。同定用の値は identity に残る。",
        })
    for _si, _bi, old, cut in pl.get("cut_paren") or []:
        out["candidates"].append({
            "kind": "型式名", "section": "", "before": old, "after": cut,
            "decide": "括弧の中が型式名だけなので括弧ごと落とす。",
        })
    for _si, _bi, line in pl["mixed"]:
        out["candidates"].append({
            "kind": "型式名", "section": "", "mixed": line,
            "decide": "★他の情報が混ざっている★。行ごと消すと情報が減るので、"
                      "どこを落とすかを2AIで決める。",
        })

    # ④ 時間で嘘になる語
    txt = io.open(os.path.join(DETAILS, slug + ".json"),
                  encoding="utf-8").read()
    for w in ("導入予定", "登場予定", "導入前", "導入後に"):
        if w in txt:
            out["candidates"].append({
                "kind": "時制", "section": "", "word": w,
                "decide": "時間で嘘になる語。落とすか言い換える（数値は触らない）。",
            })

    # ★機械が先に気づけたものは「手がかり」として別に置く★
    #   （candidates という名前のままだと「これが全部」と読める）
    out["hints"] = out["candidates"]
    out["counts"] = {k: sum(1 for c in out["hints"] if c["kind"] == k)
                     for k in HINT_KINDS}
    # ★★条件・範囲・打ち消しの語がある行を教える★★（2026-08-27）
    #   ★止める判断には使わない★＝2AIが「意味が変わっていないか」を
    #   見るときの**手がかり**。名簿で機械が判定するのはやめた。
    for sec in out["article"]["sections"]:
        for line in sec.get("body") or []:
            hits = [w for w in HINT_MARKS if w in line]
            if hits:
                out["hints"].append(
                    {"kind": "意味が変わりやすい語", "section": sec["title"],
                     "words": hits[:5], "line": line[:80],
                     "note": "この行を書き換えるときは、意味が変わっていないか"
                             "2AIで確かめて meaning_why に理由を書く"})
    # ★★打ち方をすすめる書き方★★（2026-09-08・運営者の承認）
    #   ＞ 消してもいいよ。統一されていればそれでいいのよ。触るなとは言ってない。
    #   ★手がかりであって判定ではない★＝消すか言い換えるかは2AIが決める。
    #   ★数値・狙い目のラインは残す★（消すのは言い方だけ）。
    for _sec in out["article"]["sections"]:
        for _line in _sec.get("body") or []:
            _adv = [w for w in ADVICE_MARKS if w in _line]
            if _adv:
                out["hints"].append(
                    {"kind": "打ち方をすすめる言い方",
                     "section": _sec["title"], "words": _adv[:5],
                     "line": _line[:100],
                     "note": "読者に打ち方をすすめる書き方は消す"
                             "（2026-09-08・運営者の判断）。"
                             "★数値・狙い目のラインは残し、言い方だけ直す★。"
                             "★ふつうの言葉として使っている場合は触らない★"
                             "（2AIが記事を読んで決める）。"})
    # ★★「判明次第更新」「解析待ち」など、あとで埋めると約束した文★★（2026-11-10・代役の指摘＝昔の機種39機種に
    #   残り、何か月も埋まっていなかった）。★手がかりであって判定ではない★＝出典を見て判明していれば値を書き
    #   （先に confirmed_values へ記録して numbers_from_confirmed か add_items）、まだ判明していなければ残す
    def _strs(o):
        if isinstance(o, str):
            yield o
        elif isinstance(o, dict):
            for v in o.values():
                yield from _strs(v)
        elif isinstance(o, list):
            for v in o:
                yield from _strs(v)
    _groups = [(s0.get("title") or "", [x for k, v in s0.items() if k not in ("title", "type") for x in _strs(v)])
               for s0 in out["article"]["sections"]]
    _groups.append(("（節の外）", [x for k, v in out["article"].items() if k not in ("sections", "name")
                                   for x in _strs(v)]))
    # ★機種データ（一覧の文・チェッカーの注記）も見る★（代役の指摘＝「リセット狙い目ラインは解析待ち」が残った。
    #   直すのは checker_verdict の REVISE_MODES）
    _groups.append(("（機種データ・チェッカー）", list(_strs(out.get("machine") or {}))))
    for _title, _lines in _groups:
        _sec = {"title": _title}
        for _line in _lines:
            _pm = [w for w in PENDING_MARKS if w in str(_line)] + [
                mm.group(0) for mm in _PENDING_RE.finditer(str(_line))]
            if _pm:
                out["hints"].append(
                    {"kind": "あとで埋めると約束した文", "section": _sec["title"], "words": _pm[:5],
                     "line": str(_line)[:100],
                     "note": "出典を見て判明していれば値を書く（先に confirmed_values へ記録）。"
                             "まだ判明していなければ残す（2AIが決める）"})
    # ★★一覧の文とチェッカーの線の食い違い★★（2026-11-10・代役の指摘＝観測の関数はあったが、どこにもつながっていなかった）
    try:
        import recheck as _rc_g
        import checker_verdict as _cvd_g
        _mrow = next((x for x in _sj.read_rows(os.path.join(BASE, "assets", "data", "machines.json"))
                      if x.get("slug") == slug), {})
        # ★交換率を持つ機種は一覧の文を target_display が作るので見ない★（代役の指摘＝monkeyv で誤報）
        _sv = _rc_g.check_strategy_vs_checker({"slug": slug}) if not _cvd_g.rate_keys(_mrow) else {}
        if str(_sv.get("result") or "") == "FAIL":
            out["hints"].append(
                {"kind": "一覧の文とチェッカーの線の食い違い", "section": "（機種データ・チェッカー）",
                 "words": [], "line": str(_sv.get("detail") or _sv.get("why") or "")[:160],
                 "note": "どちらが正しいかは2AIが決める。線を直すなら checker_verdict、一覧の文と記事の狙い目の箱を直すなら "
                         "checker_verdict の決定の strategy と decide_now"})
    except Exception:                                        # noqa: BLE001
        pass
    out["counts"]["_note"] = "★この数は機械が気づけた分だけ★（網羅ではない）"
    return out


# ★★節の外の直せる場所★★（2026-08-27・台帳#487）
#   ★言い換え（replace）だけ★＝行ごと消す・リード文を空にするは受け取らない。
#   節の本文と違い、同じ事実が他所に残っている保証が弱いので、
#   消すと「どちらが正解か」を選んだことになりやすい。
OUTSIDE_KINDS = ("fact", "summary", "lead",
                 # ★要素の一部だけを直す種類★（2026-08-30・台帳#512）
                 "fact_in", "summary_in", "lead_in",
                 # ★★設定示唆の札（節の直下の rows＝trigger/hint）★★（2026-11-15）
                 #   ★where に settei と言ったときだけ★当てる（言わない決定の動きは変えない）
                 "settei", "settei_in")


_REMOVED_OVERRIDE = ""


def _record_removed(slug: str, lines: list, dec: dict) -> str:
    """★消した段落を控えに残す★（2026-08-30・あとから戻せるように）

    置き場＝Documents/uchidokoro/removed_lines.jsonl（リポジトリ外）。
    ★消す判断そのものは2AIがする★。ここは記録だけ。
    """
    import datetime as _dt
    # ★試験の間は本番の控えに書かない（一時の置き場へ向け直す）★（2026-11-10・洗い出し4回目＝
    #   本番の控え1858行のうち1789行が試験の行で、本物の69行が埋もれていた）
    p = _REMOVED_OVERRIDE or _lp.doc("removed_lines.jsonl")
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    rec = {"at": _dt.datetime.now().isoformat(timespec="seconds"),
           "slug": slug,
           "finding_id": str(dec.get("finding_id") or ""),
           "decided_by": list(dec.get("decided_by") or []),
           "lines": list(lines)}
    with io.open(p, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return p


def check_claims(claims, published: str):
    """出どころの形が正しいか（★2AIが勝手な条件を名乗れないように★）。"""
    if not isinstance(claims, list) or not claims:
        return "claims_from は1件以上の一覧で書いてください"
    for c in claims:
        if not isinstance(c, dict):
            return "claims_from の中身は辞書で書いてください"
        src = str(c.get("source") or "")
        if not src:
            return "claims_from には source（出どころの逐語）が要ります"
        if src not in published:
            return ("出どころの逐語が、この機種の公開データに"
                    f"見つかりません: {src[:44]!r}")
        for key in ("metric", "value"):
            v = str(c.get(key) or "")
            if not v:
                return f"claims_from には {key} が要ります: {src[:30]!r}"
            if v not in src:
                return (f"{key}（{v!r}）が出どころの中にありません: "
                        f"{src[:40]!r}")
        cond = str(c.get("condition") or "")
        if cond and cond not in src:
            return (f"condition（{cond!r}）が出どころの中にありません: "
                    f"{src[:40]!r}")
    return None


def drop_spot(d: dict, text: str, used=None):
    """★消す先を決める唯一の場所★（返すのは (節の番号, 行の番号) か None）

    ★書き込みの計画と、許可の判定が、同じ場所を見るために切り出した★
      （2026-08-28・Codexの8回目の指摘2）
      ★直す前は、許可は「いちばん多い入れ物」を見て、
        書き込みは「最初に当たった節」を書いていた★＝
      節Bに2件あれば、節Aの1件を消せた（自分で再現した）。

    ★`used` にもう決めた行を渡すと、その行は飛ばす★
      （2026-08-28・Codexの9回目の指摘2）
      ★毎回もとの記事から探すと、同じ「消す」を2件並べたときに
        両方が同じ行を指し、2件やったと報告して1件しか消さない★。
    """
    seen = used or set()
    for si, sec in enumerate(d.get("sections") or []):
        if not isinstance(sec, dict):
            continue
        for bi, line in enumerate(sec.get("body") or []):
            if isinstance(line, str) and line == text and (si, bi) not in seen:
                return si, bi
    return None


def _dup_count(d: dict, text: str) -> int:
    """★これから消す節の中に、丸ごと同じものがいくつあるか★

    ★他の入れ物の重複を根拠にしない★（2026-08-28・Codexの8回目の指摘2）
      消すのは `drop_spot` が決めた1行なので、
      数えるのも**その行が入っている節の本文だけ**。
    """
    spot = drop_spot(d, text)
    if spot is None:
        return 0
    si, _bi = spot
    body = ((d.get("sections") or [])[si] or {}).get("body") or []
    return sum(1 for x in body if x == text)


_UNIT_END = "。\n"


def _unit_of(text: str, i: int, j: int) -> tuple:
    """★検査する「意味のまとまり」★＝変更を含む一文（2026-08-30）

    ★なぜ要るか（Codexの1回目の指摘）★＝
      部分文字列そのものだけを検査すると、
      ★数値を含まない部分の書き換えで、係り先だけを黙って変えられる★。
        元:「等価交換ではCZ間330G〜、現金投資ではCZ間350G〜。」
        「等価交換では」→「現金投資では」で 330G の意味が変わるのに、
        span に数値が無いので検査が1つも走らなかった。
    ＝★部分文字列は「場所の特定」にだけ使い、検査は一文で行う★。
    """
    s = 0
    for k in range(i - 1, -1, -1):
        if text[k] in _UNIT_END:
            s = k + 1
            break
    # ★変更が すでに文の切れ目で終わっているなら、次の文まで広げない★
    #   （2026-08-30・自分で踏んだ＝一文だけ直したいのに次の文を巻き込んだ）
    if j > 0 and text[j - 1] in _UNIT_END:
        return s, j
    e = len(text)
    for k in range(j, len(text)):
        if text[k] in _UNIT_END:
            e = k + 1
            break
    return s, e


def _elems(d: dict, where: str) -> list:
    """`where` で指す置き換え先の文字列を全部集める（★場所の特定用★）。"""
    out = []
    w = str(where or "")
    # ★★セルの座標なら、そのセル1個だけ★★（2026-09-18・Codexの指摘）
    #   ★直す前は0件になっていた★＝セルの一部だけを直すとき、
    #   「文のまとまりまで広げて確かめる」検査（`check_range`）が
    #   **候補0件で素通り**し、指定した短い文字のまま後段へ渡っていた。
    _cc = cell_target(w)
    if _cc:
        _si, _ti, _ri, _ci = _cc
        try:
            _cell = d["sections"][_si]["tables"][_ti]["rows"][_ri][_ci]
        except Exception:                                    # noqa: BLE001
            _cell = None
        return [_cell_str(_cell)] if _cell_str(_cell) is not None else []
    # ★★設定示唆の札を名指ししたら、その行の trigger と hint だけ★★（2026-12-05）
    if settei_target(w):
        _sr = _settei_row_at(d, w)
        return ([_sr[k] for k in ("trigger", "hint") if isinstance(_sr.get(k), str)]
                if _sr is not None else [])
    # ★★本文の段落を名指ししたら、その段落1つだけ★★（2026-11-05）
    if body_target(w):
        _bx = _body_at(d, w)
        return [_bx] if _bx is not None else []
    if w in ("", "body", "table_note"):
        for sec in (d.get("sections") or []):
            if not isinstance(sec, dict):
                continue
            if w in ("", "body"):
                out += [x for x in (sec.get("body") or [])
                        if isinstance(x, str)]
            if w in ("", "table_note"):
                out += [t.get("note") for t in (sec.get("tables") or [])
                        if isinstance(t, dict)
                        and isinstance(t.get("note"), str)]
    # ★★表の小見出し（label）も直せる場所にする★★（2026-11-10・代役の指摘＝設定示唆の表の
    #   「※現在解析待ちです。情報が公開され次第更新します。」が5機種に残り、直す道が無かった）
    if w in ("", "table_label"):
        for sec in (d.get("sections") or []):
            if isinstance(sec, dict):
                out += [t.get("label") for t in (sec.get("tables") or [])
                        if isinstance(t, dict) and isinstance(t.get("label"), str)]
    if w in ("", "fact"):
        for row in (d.get("factTable") or []):
            if isinstance(row, (list, tuple)):
                out += [c for c in row if isinstance(c, str)]
    if w in ("", "summary"):
        for box in (d.get("summaryBoxes") or []):
            if isinstance(box, dict):
                out += [box[k] for k in ("label", "value")
                        if isinstance(box.get(k), str)]
    if w in ("", "lead") and isinstance(d.get("lead"), str):
        out.append(d["lead"])
    if w == "settei":
        # ★札は where に settei と言ったときだけ★（言わない決定の動きを変えない・Codexの指摘）
        for sec in (d.get("sections") or []):
            if isinstance(sec, dict) and sec.get("type") == "settei":
                for r in (sec.get("rows") or []):
                    out += [v for _k, v in _settei_cells(r)]
    return out


def _settei_cells(row) -> list:
    """★札の (場所, 文字) を並べる1か所★（2026-12-19）＝dict の札は trigger / hint、
    配列の札（["きっかけ", "示唆"]）は 0 / 1。文字でないものは並べない。"""
    if isinstance(row, dict):
        return [(k, row[k]) for k in ("trigger", "hint") if isinstance(row.get(k), str)]
    if isinstance(row, (list, tuple)):
        return [(i, row[i]) for i in range(min(len(row), 2)) if isinstance(row[i], str)]
    return []


def check_range(d: dict, a: dict) -> tuple:
    """★検査に使う before / after を決める★（2026-08-30・台帳#512）

    返すもの: (検査用のbefore, 検査用のafter, 断る理由 or None)

    ・`before` が要素まるごと … いままでどおり、そのまま検査する
    ・`before` が要素の一部   … ★変更を含む一文まで広げて検査する★
      条件＝`where` の指定があり、候補要素が記事全体でちょうど1つ、
            その要素の中に `before` がちょうど1回
    ・一文をまたぐ変更は断る（どこまでが1つの主張か決められないため）
    """
    b = str(a.get("before") or "")
    af = str(a.get("after") or "")
    where = str(a.get("where") or "")
    if not b:
        return b, af, None
    elems = _elems(d, where)
    if any(e == b for e in elems):
        return b, af, None                  # 要素まるごと（従来どおり）
    if not where:
        return b, af, ("段落の一部だけを直すときは where で場所を"
                       "指定してください（body / table_note / table_label / fact / "
                       "summary / lead）")
    hit = [e for e in elems if b in e]
    if not hit:
        return b, af, None                  # 見つからない → 後段が知らせる
    if len(hit) > 1:
        return b, af, (f"この文字は {where} の中に {len(hit)} か所あります。"
                       "どれを直すか決められません（もっと長く指定してください）")
    e = hit[0]
    if e.count(b) != 1:
        return b, af, (f"この文字は同じ段落の中に {e.count(b)} 回あります。"
                       "どれを直すか決められません（もっと長く指定してください）")
    i = e.index(b)
    j = i + len(b)
    # ★指定そのものが一文をまたいでいたら断る★（2026-08-30・自分で踏んだ）
    #   ★またぐと「どこまでが1つの主張か」を機械が決められない★
    if any(ch in _UNIT_END for ch in b[:-1]):
        return b, af, ("指定が一文をまたいでいます。"
                       "一文ずつに分けて指定してください")
    s, t = _unit_of(e, i, j)
    if s > i or t < j:
        return b, af, ("変更が一文をまたいでいます。"
                       "一文ずつに分けて指定してください")
    ne = e[:i] + af + e[j:]
    if not "".join(ne.split()).strip("。、・／|-*＊＿_ 　"):
        return b, af, "この直し方だと、段落が記号だけになります"
    s2, t2 = _unit_of(ne, i, i + len(af))
    return e[s:t], ne[s2:t2], None


def _where_hits(d: dict, before, settei: bool = False) -> list:
    """その文字が記事のどこに何か所あるかを数える（2026-08-27・指摘4）。"""
    # ★★「何か所あるか」を数える★★（2026-08-27・Codexの2回目の指摘2）
    #   ★直す前は「本文・表…という種類」を数えていた★ので、
    #   ★同じ本文に同じ行が2つあっても1と数えて素通りした★
    #   ＝先頭が書き換わり、どちらを直したのか決められない。
    got = []
    for sec in (d.get("sections") or []):
        if not isinstance(sec, dict):
            continue
        got += ["本文" for x in (sec.get("body") or []) if x == before]
        got += ["表の注記" for t in (sec.get("tables") or [])
                if isinstance(t, dict) and t.get("note") == before]
        got += ["表の小見出し" for t in (sec.get("tables") or [])
                if isinstance(t, dict) and t.get("label") == before]
        if settei and sec.get("type") == "settei":
            # ★札は where に settei と言ったときだけ数える★（言わない決定の動きを変えない・Codexの指摘）
            got += ["設定示唆の札" for r in (sec.get("rows") or [])
                    for _k, v in _settei_cells(r) if v == before]
    for row in (d.get("factTable") or []):
        if isinstance(row, (list, tuple)):
            got += ["基本情報表" for c in row if c == before]
    for box in (d.get("summaryBoxes") or []):
        if isinstance(box, dict):
            got += ["要約ボックス" for k in ("value", "label")
                    if box.get(k) == before]
    if d.get("lead") == before:
        got.append("リード文")
    return got


_ROW_AT = None


def row_target(where: str):
    """`where` から (節の番号, 表の番号, 行の番号) を取り出す。

    ★汎用の指し方にしない★（Codexの助言）＝この形だけを受ける。
      例: "sections[6].tables[0].rows[5]"
    """
    global _ROW_AT
    if _ROW_AT is None:
        import re as _re4
        _ROW_AT = _re4.compile(
            r"\Asections\[(\d+)\]\.tables\[(\d+)\]\.rows\[(\d+)\]\Z")
    m = _ROW_AT.match(str(where or ""))
    if not m:
        return None
    return tuple(int(x) for x in m.groups())


_SETTEI_AT = None


def settei_target(where: str):
    """`where` から設定示唆の札の (節, 行) を取り出す（2026-12-05・朝タスク）。

    ★汎用の指し方にしない★＝この形だけを受ける。例: "sections[7].rows[2]"
    ★なぜ要るか★＝同じ札の文字（「設定示唆あり（詳細解析待ち）」など）が
    1つの節に何行もあると、where="settei" ではどれを直すか決められず、
    出典で分かった中身に書き換えられなかった（2026-12-05 の実測で24記事）。
    ★その節が type=settei でなければ使わない★（呼ぶ側が確かめる）。
    """
    global _SETTEI_AT
    if _SETTEI_AT is None:
        import re as _re6
        _SETTEI_AT = _re6.compile(r"\Asections\[(\d+)\]\.rows\[(\d+)\]\Z")
    m = _SETTEI_AT.match(str(where or ""))
    if not m:
        return None
    return tuple(int(x) for x in m.groups())


def _settei_row_at(d: dict, where: str):
    """名指しした札の行（dict）。type=settei の節の rows に無ければ None。"""
    st = settei_target(where)
    if not st:
        return None
    try:
        sec = d["sections"][st[0]]
        if not (isinstance(sec, dict) and sec.get("type") == "settei"):
            return None
        row = sec["rows"][st[1]]
    except Exception:                                    # noqa: BLE001
        return None
    return row if isinstance(row, dict) else None


_CELL_AT = None


def cell_target(where: str):
    """`where` から (節, 表, 行, 列) を取り出す（2026-09-18・台帳#698）。

    ★汎用の指し方にしない★＝この形だけを受ける。
      例: "sections[1].tables[0].rows[7][1]"
    """
    global _CELL_AT
    if _CELL_AT is None:
        import re as _re5
        _CELL_AT = _re5.compile(
            r"\Asections\[(\d+)\]\.tables\[(\d+)\]\.rows\[(\d+)\]\[(\d+)\]\Z")
    m = _CELL_AT.match(str(where or ""))
    if not m:
        return None
    return tuple(int(x) for x in m.groups())


_BODY_AT = None


def body_target(where: str):
    """`where` から (節, 段落) を取り出す（2026-11-05・朝タスク）。

    ★汎用の指し方にしない★＝この形だけを受ける。例: "sections[3].body[0]"
    ★なぜ要るか★＝同じ決まり文句が複数の節の本文にあると、"body" では
    どれを直すか決められず、分かっている事実を書けなかった（super_binmusume のリセット情報）。
    """
    global _BODY_AT
    if _BODY_AT is None:
        import re as _re6
        _BODY_AT = _re6.compile(r"\Asections\[(\d+)\]\.body\[(\d+)\]\Z")
    m = _BODY_AT.match(str(where or ""))
    if not m:
        return None
    return tuple(int(x) for x in m.groups())


def _body_at(d: dict, where: str):
    """名指しした本文の段落（文字）を返す。無ければ None。"""
    bt = body_target(where)
    if not bt:
        return None
    try:
        x = d["sections"][bt[0]]["body"][bt[1]]
    except Exception:                                        # noqa: BLE001
        return None
    return x if isinstance(x, str) else None


def _cell_str(cell):
    """★セルの読者に出る文字★＝文字のセルはそのまま／設定示唆の札は text（ほかの形は None）"""
    if isinstance(cell, str):
        return cell
    if (isinstance(cell, dict) and isinstance(cell.get("text"), str)
            and set(cell) <= {"text", "badge"}):
        return cell["text"]
    return None


def _set_cell(row: list, ci: int, text: str, badge=None) -> None:
    """★セルの文字を書き換える★＝札なら強さの印（badge）は元のまま残す（2026-10-29）。
    ★決定が badge を書いたときだけ印も変える★（2026-10-30・朝タスクが「札の強さの印は道具で直せず」と残していた）"""
    if isinstance(row[ci], dict):
        row[ci] = dict(row[ci], text=text)
        if badge is not None:
            row[ci]["badge"] = badge
    else:
        row[ci] = text


def badge_problem(a: dict, cell) -> str:
    """★札の強さの印を書き換える決定が受け取れるか★（空文字＝受け取れる）

    ★印は札のセルにだけ・決まった5つの値だけ・意味の変化なので2AIの理由（meaning_why 15字以上）が要る★
    """
    if "badge" not in a:
        return ""
    if not (isinstance(cell, dict) and "badge" in cell):
        return f"強さの印は設定示唆の札のセルにしか書けません（{a.get('where') or ''}）"
    import gates as _gb
    if a.get("badge") not in _gb._BADGE_VALUES:
        return f"強さの印は {'・'.join(_gb._BADGE_VALUES)} のどれかです: {a.get('badge')!r}"
    if len(str(a.get("meaning_why") or "").strip()) < 15:
        return "強さの印を変えるときは、なぜその強さかを meaning_why に書いてください（15字以上）"
    return ""


def _cell_at(sec, si, want_si, ti, ri, ci):
    """いま見ている節が指定の節なら、そのセルの中身を返す（無ければ None）。

    ★節の番号まで一致を求める★＝別の節の同じ位置を書き換えないため。
    ★設定示唆の札（{"text", "badge"}）は text だけを見る★（2026-10-29・強さの印は変えない）。
    """
    if si != want_si:
        return None
    try:
        cell = sec["tables"][ti]["rows"][ri][ci]
    except Exception:                                        # noqa: BLE001
        return None
    return _cell_str(cell)


def cell_plan(sec, si: int, where: str, before: str):
    """★セルを直すときの組み立て★＝ここだけが決める（2026-09-18・台帳#698）

    戻り値＝(種類, (表, 行, 列)) か None。
    ★同じ規則を2か所に書かない★＝本番も試験もこの関数を通す（罠③）。
    """
    ct = cell_target(where)
    if not ct:
        return None
    _si, _ti, _ri, _ci = ct
    cell = _cell_at(sec, si, _si, _ti, _ri, _ci)
    if cell is None:
        return None
    if cell == before:
        return ("table_cell", (_ti, _ri, _ci))
    if before and cell.count(before) == 1:
        return ("table_cell_in", (_ti, _ri, _ci))
    return None


def _plan_kinds(detail: dict, where: str, before: str, after: str) -> list:
    """★試験用★＝その指定で、どの種類の書き換えが組まれるかを見る。

    ★判定は本番と同じ `cell_plan` を通す★（手作りの答えを採点しない・罠①）。
    """
    out = []
    for si, sec in enumerate(detail.get("sections") or []):
        got = cell_plan(sec, si, where, before)
        if got:
            out.append(got[0])
    return out


def _cell_text(c):
    """セルの表示文字列（文字ならそのまま／辞書なら text）。"""
    if isinstance(c, str):
        return c
    if isinstance(c, dict) and isinstance(c.get("text"), str):
        return c["text"]
    return None


def split_row_plan(row, after, sep: str):
    """★潰れた行を分ける★（2026-09-01）

    返すもの: (分けたあとの行の並び, 問題があれば説明)

    ★機械が守る線★
      ・区切りは空文字にできない
      ・分けたあとは2行以上／列の数はどの行も元と同じ
      ・空のセルを作らない
      ・★どの列も「元のセル == 分けたセルを区切りでつないだもの」★
        ＝1文字も足していない・減らしていない
      ・元が文字なら文字のまま／元が辞書ならその辞書を写して text だけ差し替える
        （バッジなどの飾りは元のまま引き継ぐ＝強さを付け直さない）
    """
    if not isinstance(row, (list, tuple)) or not row:
        return None, "元の行が並びではありません"
    if not isinstance(sep, str) or sep == "":
        return None, "区切り（sep）が要ります"
    if not isinstance(after, (list, tuple)) or len(after) < 2:
        return None, "分けたあとは2行以上にしてください"
    ncol = len(row)
    for r in after:
        if not isinstance(r, (list, tuple)) or len(r) != ncol:
            return None, f"分けたあとの行は {ncol} 列にしてください"
        for c in r:
            if not isinstance(c, str) or not c.strip():
                return None, "分けたあとのセルは、空でない文字にしてください"
    for ci in range(ncol):
        src = _cell_text(row[ci])
        if src is None:
            return None, f"{ci + 1}列目のセルの形が分かりません"
        # ★守りを消したときに「例外で落ちる」のではなく「答えが変わる」ように★
        #   （2026-09-01・壊し方の確認で判明＝落ちただけでは証拠にならない）
        joined = sep.join(str(r[ci]) if ci < len(r) else "" for r in after)
        if joined != src:
            return None, (f"{ci + 1}列目が、元のセルと一致しません"
                          f"（{joined[:30]!r} / {src[:30]!r} のはず）")
    out = []
    for r in after:
        line = []
        for ci in range(ncol):
            base = row[ci]
            if ci >= len(r):
                return None, "分けたあとの行の列が足りません"
            if isinstance(base, dict):
                line.append({**base, "text": str(r[ci])})
            else:
                line.append(str(r[ci]))
        out.append(line)
    return out, ""


def drop_sentence_from(text: str, sentence: str):
    """★要素から一文だけを落とす★（2026-09-01）

    返すもの: (落とした後の文字列, 問題があれば説明)

    ★落とす以外を1文字も変えない★＝
    文の範囲（`style_check.sentence_spans`）で切り出して確かめる。
    ★完全な一文として1回だけ在ること★＝
    部分一致で落とすと、文の途中を切って意味を壊す。
    """
    import style_check as _sc
    t = str(text or "")
    want = str(sentence or "")
    if not want:
        return t, "落とす文が空です"
    spans = [(a2, b2) for a2, b2 in _sc.sentence_spans(t)
             if t[a2:b2].strip() == want.strip()]
    # ★守りを消したときに「例外で落ちる」のではなく「答えが変わる」ようにする★
    #   （2026-09-01・壊し方の確認で判明＝落ちただけでは守りの証拠にならない）
    a2, b2 = spans[0] if spans else (0, 0)
    if len(spans) != 1:
        return t, (f"その文は、この要素の中に完全な一文として "
                   f"{len(spans)} か所あります（1つに定まりません）")
    out = t[:a2] + t[b2:]
    # ★落とした以外を1文字も変えていないことを確かめる★
    if len(out) + (b2 - a2) != len(t) or t[:a2] != out[:a2] \
            or t[b2:] != out[a2:]:
        return t, "落とした以外の文字が変わっています"
    if not out.strip():
        return t, "落とすと、その要素が空になります"
    return out, ""


def _outside_plan(d: dict, a: dict, where: str = "") -> tuple | None:
    """節の外（基本情報表・要約ボックス・リード文）で当たる場所を探す。

    返すもの: (種類, 場所1, 場所2, 決定) ／ 当たらなければ None
    ★言い換えのときだけ探す★
    """
    if a.get("op") != "replace":
        return None
    before = a.get("before")
    # ★★札の行を名指ししたら、その行だけを見る★★（2026-12-05）＝
    #   ★trigger と hint のどちらか1つに丸ごと一致するときだけ★（一部の直しは受けない＝
    #   一部の直しは検査を一文に広げるので、文の切れ目の作り方で数値の検査を抜けられる・Codexの指摘）
    _st = settei_target(where)
    if _st:
        _sr = _settei_row_at(d, where)
        if _sr is None or not before:
            return None
        keys = [k for k in ("trigger", "hint")
                if isinstance(_sr.get(k), str) and _sr[k] == before]
        return ("settei", _st, keys[0], a) if len(keys) == 1 else None
    if where and where not in ("fact", "summary", "lead", "settei"):
        return None
    if where == "settei":
        # ★★設定示唆の札★★（2026-11-15）＝type=settei の節の rows の trigger / hint だけ
        #   ★丸ごと一致を先に・部分は1回だけ★（ほかの場所と同じ決まり）
        for exact in (True, False):
            for si, sec in enumerate(d.get("sections") or []):
                if not (isinstance(sec, dict) and sec.get("type") == "settei"):
                    continue
                for ri, row in enumerate(sec.get("rows") or []):
                    for key, v in _settei_cells(row):
                        if exact and v == before:
                            return ("settei", (si, ri), key, a)
                        # ★配列の札は丸ごと一致だけ★（2026-12-19・Codexの指摘＝一部置換は検査を一文で切るので、
                        #   セルの残りの数字が検査から外れる。名指しの経路と同じ決まり）
                        if not exact and isinstance(row, dict) and before and v.count(before) == 1:
                            return ("settei_in", (si, ri), key, a)
        return None
    # ★★丸ごと一致を先に見る★★（部分一致より優先＝いままでの動きを変えない）
    #   ★_in が付く種類は「その要素の一部だけを直す」★（2026-08-30・台帳#512）
    for exact in (True, False):
        for ri, row in enumerate(d.get("factTable") or []):
            if where and where != "fact":
                break
            if not isinstance(row, (list, tuple)):
                continue
            for ci, cell in enumerate(row):
                if not isinstance(cell, str):
                    continue
                if exact and cell == before:
                    return ("fact", ri, ci, a)
                if not exact and where and before \
                        and cell.count(before) == 1:
                    return ("fact_in", ri, ci, a)
        for bi, box in enumerate(d.get("summaryBoxes") or []):
            if where and where != "summary":
                break
            if not isinstance(box, dict):
                continue
            for key in ("value", "label"):
                v = box.get(key)
                if not isinstance(v, str):
                    continue
                if exact and v == before:
                    return ("summary", bi, key, a)
                if not exact and where and before and v.count(before) == 1:
                    return ("summary_in", bi, key, a)
        if (not where or where == "lead") and isinstance(d.get("lead"), str):
            if exact and d["lead"] == before:
                return ("lead", 0, 0, a)
            if not exact and where and before \
                    and d["lead"].count(before) == 1:
                return ("lead_in", 0, 0, a)
    return None


def _write_outside(d: dict, kind: str, i1, i2, after: str,
                   before: str = "") -> None:
    """節の外へ書き戻す（★探す側と書く側で同じ場所の指し方を使う★）。

    ★`_in` が付く種類は、その要素の中の `before` を1回だけ置き換える★
    （2026-08-30・台帳#512）。
    """
    def _put(cur: str) -> str:
        if kind.endswith("_in"):
            return cur.replace(before, after, 1)
        return after
    if kind in ("fact", "fact_in"):
        d["factTable"][i1][i2] = _put(d["factTable"][i1][i2])
    elif kind in ("summary", "summary_in"):
        d["summaryBoxes"][i1][i2] = _put(d["summaryBoxes"][i1][i2])
    elif kind in ("lead", "lead_in"):
        d["lead"] = _put(d["lead"])
    elif kind in ("settei", "settei_in"):
        _si, _ri = i1
        _row = d["sections"][_si]["rows"][_ri]
        _row[i2] = _put(_row[i2])


def _load_decision(path: str) -> dict:
    d = _sj.read_json(path, expect=dict)
    if d.get("schema_version") != SCHEMA:
        raise ValueError(f"知らない形です: {d.get('schema_version')!r}")
    by = d.get("decided_by")
    # ★★判断者は「違う名前が2つ以上」★★（2026-08-27・Codexの3回目）
    #   ★直す前は件数だけ見ていた★ので、["Claude","Claude"] でも
    #   「2AIで決めた」ことになった＝ひとりで決めた結論が通る。
    if not isinstance(by, list) or len({str(x).strip().lower()
                                        for x in by if str(x).strip()}) < 2:
        raise ValueError(
            "decided_by に**違う**判断者が2つ以上要ります（2AIで決めるため）: "
            + str(by)[:40])
    if not d.get("slug"):
        raise ValueError("slug がありません")
    # ★★記事の指紋は必ず要る★★（2026-08-27・Codexの3回目の指摘4）
    #   ★直す前は「書いてあれば照合する」だった★ので、
    #   書かなければ「いつの記事に対する判断か」の確認を丸ごと外せた。
    _s = str(d.get("source_sha256") or "")
    if len(_s) != 64 or any(c not in "0123456789abcdef" for c in _s.lower()):
        raise ValueError(
            "判断したときの記事の指紋（source_sha256・64桁）が要ります")
    acts = d.get("actions")
    if not isinstance(acts, list) or not acts:
        raise ValueError("actions がありません")
    for a in acts:
        if a.get("op") not in ("drop", "replace", "drop_line",
                               "drop_sentence", "split_row",
                               "drop_section", "drop_row"):
            raise ValueError(f"知らない操作です: {a.get('op')!r}")
        if not a.get("why"):
            raise ValueError("理由の無い操作は受け取りません")
        if a["op"] == "split_row" and not (
                a.get("where") and a.get("before") and a.get("after")):
            return None, ("行を分けるときは where / before / after が要ります")
        if a["op"] in ("drop", "drop_line", "drop_sentence") \
                and not a.get("text"):
            raise ValueError("drop には消す行の逐語が要ります")
        if a["op"] == "replace" and not (a.get("before") and a.get("after")):
            raise ValueError("replace には before と after が要ります")
        # ★★before / after は文字だけ★★（2026-12-19・Codexの指摘＝after に {"text","badge"} を渡すと、
        #   検査は文字に直して通り、書くときは辞書のまま入って強さの印の決まり（badge の検査）を抜けられた）
        if a["op"] == "replace" and not (isinstance(a.get("before"), str) and isinstance(a.get("after"), str)):
            raise ValueError("replace の before と after は文字で書いてください（印を変えるときは badge で）")
        if a["op"] == "drop_section" and not a.get("text"):
            raise ValueError("drop_section には消す節の見出し（text）が要ります")
        if a["op"] == "drop_row" and not (
                a.get("where") and a.get("text") and isinstance(a.get("before"), list)):
            raise ValueError("drop_row には where / text / before（行まるごと）が要ります")
    return d


def _machine_row(slug: str) -> dict:
    """この機種について machines.json が持っているもの（★読むだけ★）"""
    try:
        rows = _sj.read_rows(os.path.join(BASE, "assets", "data",
                                          "machines.json"))
        return next((x for x in rows if x.get("slug") == slug), {}) or {}
    except Exception:                                        # noqa: BLE001
        return {}


def _is_kana(c: str) -> bool:
    """★ひらがな1文字か★＝数字のすぐ後ろがひらがななら単位ではない（「1/300です」の「で」）"""
    return len(c) == 1 and "ぁ" <= c <= "ゟ"


def confirmed_source(slug: str, field) -> str | None:
    """★確定値の記録を、出どころの文字列として返す★（無い・読めない・形が違えば None＝断る）

    ★その機種の記録だけ★（for_slug_checked＝契約つき）・★項目名は完全一致★。
    返すのは記録の値を文字にしたもの（数字は単位ごと＝「98.9%」）。足す数値はこの中に全部あること
    """
    if not isinstance(field, str) or not field.strip() or not re.fullmatch(r"[a-z0-9_]+", slug or ""):
        return None
    try:
        import confirmed_values as _cvd
        rec = _cvd.for_slug_checked(slug).get(field)
    except Exception:                                    # noqa: BLE001
        return None
    if not isinstance(rec, dict) or "value" not in rec:
        return None
    # ★★出典と照合した値だけから作る★★（Codex review confirmed の1）＝記録の値には照合しない欄
    #   （_ で始まるメモ・単位・注記など）もあり、丸ごと文字にするとメモの数字まで出どころになった。
    #   照合の対象は confirmed_values._tokens と同じ決め方。並びの名前（設定の番号など）は残す
    skip = getattr(_cvd, "_TOKEN_SKIP", ("unit", "note", "benefit", "counted", "phase", "role", "kind"))
    parts = []

    def _walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if str(k).startswith("_") or k in skip:
                    continue
                parts.append(str(k))
                _walk(x)
        elif isinstance(v, list):
            for x in v:
                _walk(x)
    _walk(rec["value"])
    parts += [str(x) for x in _cvd._tokens(rec["value"])]
    return " / ".join(parts) if parts else None


def pochipochi_source(slug: str, rate_key, path: str = "") -> str | None:
    """★ポチポチくんの控えの設定別の確率を、出どころの文字列として返す★（無い・読めない・形が違えば None＝断る）

    ★なぜ★（2026-11-07）＝控え（assets/data/pochipochi.json）は pochipochi.py が独立2出典の逐語と照合し、
    判断者の組がそろったときだけ書く。toaru_index2 では記事が「CZ確率の設定4〜6は未確認」と書いたまま、
    カウンターは2社一致の値を使っていた＝記事の側へ足す道が無かった。
    ★その機種・その rateKey だけ★（注記・画面の名前の数字は入れない）。返すのは「設定 / 値」の並び
    """
    if not isinstance(rate_key, str) or not rate_key.strip() or not re.fullmatch(r"[a-z0-9_]+", slug or ""):
        return None
    try:
        import pochipochi as _pc
        data = _pc.load(path or None)
        rates = ((data.get("configs") or {}).get(slug) or {}).get("rates") or {}
        row = rates.get(rate_key)
    except Exception:                                    # noqa: BLE001
        return None
    if not isinstance(row, dict) or not row:
        return None
    parts = []
    for k, v in row.items():
        if not isinstance(v, str) or not v.strip():
            return None
        parts += [str(k), v]
    return " / ".join(parts)


def _strip_kana(n: str) -> str:
    """★名指しの末尾のひらがなを落とす★（2026-10-29）＝ひらがなを単位と読まなくなる前に合意した
    決定は「397.2と」のように名指ししている。読み方を変えても、合意済みの決定を無駄にしない"""
    return n[:-1] if n and _is_kana(n[-1]) else n


def _named_numbers(dec: dict) -> set:
    """★numbers_removed の名指しを、いまの数値の読み方にそろえた集合★（元の書き方も残す）"""
    out = set()
    for x in (dec.get("numbers_removed") or []):
        if isinstance(x, dict) and x.get("n"):
            out |= {str(x["n"]), _strip_kana(str(x["n"]))}
    return out


def _numbers(s: str) -> list:
    """★数値は「すぐ後ろの1文字」ごと見る★（2026-08-27・Codexの指摘3）

    ★直す前は裸の数字だけ見ていた★ので、
    「天井は500Gです」を消しても、無関係な「獲得は500枚」が残っていれば
    ★同じ数値が記事に残っている★と判定して通していた。
    ＝読者から天井の値が消える。

    ★単位の名簿は作らない★（例外リストの型になる）。
    すぐ後ろの1文字を付けるだけで G と 枚 は別物になる。
    """
    out = []
    s = str(s or "")
    for end, tok in _num_spans(s):
        tail = s[end:end + 1]
        # ★区切りや文の終わりは単位ではない★（付けると別物になってしまう）
        # ★ひらがなも単位ではない★（2026-10-29・numbers_with_unit と同じ決まり＝_is_kana の1か所）
        if tail in _TAIL_DELIMS or _is_kana(tail):
            out.append(tok)
        else:
            out.append(tok + tail)
    return out


# ★★数値の読み方は1か所★★（2026-09-25・Codexの指摘）
#   ★符号は数値の一部★＝「+500枚」と「-500枚」は別の値。
#   ★符号のあとの空白も符号として読む★（「- 500枚」「▲ 500枚」。直す前は
#   符号が落ちて「500枚」と読み、出どころの検査に入らなかった）。
#   ★数字の直後の「-」は範囲の区切り★（「100-200G」）なので符号にしない。
#   ★カウンターの一覧の文の検査（checker_verdict）もこれを使う★（2か所に書かない）。
NUM_PATTERN = (r"(?<![\d.])[-−▲△+＋][ \u3000\t]*\d+(?:\.\d+)?"
               r"|\d+(?:\.\d+)?")
_SIGNS = "-−▲△+＋"
# ★数値のすぐ後ろが「単位ではない」文字★（`_numbers` と `numbers_with_unit` で共通）
_TAIL_DELIMS = ("", " ", "\u3000", "、", "。", "／", "/", "・", "）", ")",
                "」", "\n", "\t", "，", ",", '"')   # ★「"」は記事データ（JSON）の文字列の終わり★
# ★範囲の「〜」は単位ではない★（単位つきで比べるときだけ外す）
_NOT_UNIT = ("〜", "~", "～")


def _num_spans(s: str) -> list:
    """★数値の読み方の本体★ → [(終わりの位置, 符号つきの数値)]（空白は詰める）

    ★空白をはさんだ範囲（「100 - 200G」）の「-」は符号にしない★
    （2026-09-25・Codexの指摘）＝符号の前を空白を飛ばして見て、数字なら範囲。
    """
    import re
    s = str(s or "")
    out = []
    for m in re.finditer(NUM_PATTERN, s):
        tok = m.group(0)
        if tok[0] in _SIGNS:
            prev = s[:m.start()].rstrip(" \u3000\t")
            # ★範囲の区切りになりうるのは「-」「−」だけ★（▲△+＋は常に符号）。
            # ★しかも符号のあとに空白があるときだけ★（「100 - 200G」）＝
            #   「設定1 -500枚」のように符号の直後に数字が続くなら符号
            #   （2026-09-25・Codexの3回目）。
            if tok[0] in "-−" and tok[1:2] in (" ", "\u3000", "\t") \
                    and prev and (prev[-1].isdigit() or prev[-1] == "."):
                tok = tok.lstrip(_SIGNS + " \u3000\t")
        out.append((m.end(), "".join(tok.split())))
    return out


def signed_numbers(s: str) -> list:
    """★符号つきの数値（単位は付けない・空白は詰める）★"""
    return [tok for _end, tok in _num_spans(s)]


def numbers_with_unit(s: str) -> list:
    """★（符号つきの数値, 単位）の組★（2026-09-25・Codexの指摘）

    単位は、すぐ後ろの1文字が区切り（空白・句読点・括弧）でも「〜」でもないとき。
    ★記号の単位（%・‰）も単位★（2026-09-25・Codexの3回目＝70% を 70‰ に変えても通った）。
    ★「700G」と「700枚」を別物として比べる★ためのもの。
    """
    s = str(s or "")
    # ★ひらがなは単位ではない★（2026-10-29）＝「1/300」と「1/300です」を別の数値と読み、
    #   朝タスクが文末だけの直し（体言止め→です・ます）を「数値が変わる」として毎回見送っていた。
    #   単位はG・枚・回・周・%・pt・スルー（カタカナ）などで、ひらがなの単位は無い
    return [(tok, "" if (s[end:end + 1] in _TAIL_DELIMS + _NOT_UNIT
                         or _is_kana(s[end:end + 1]))
             else s[end:end + 1])
            for end, tok in _num_spans(s)]


# ★★意味をひっくり返す印★★（2026-08-27・Codexの2回目の指摘1）
#   ★内容語だけ見ていた★ので、ひらがなだけで意味を反転できた＝
#     「天井は500Gです。」→「天井は500Gではありません。」が通っていた
#     （新しい内容語なし・数値も同じなので、どの検査にも当たらない）。
#   ★これは名簿だが、意味の判断ではない★＝
#     機械が「正しいか」を決めるのではなく、
#     ★打ち消し・大小の印が**新しく現れたら断る**★だけ。
#   ★断ってよい理由★＝打ち消しや大小を入れ替えるのは
#     **事実を変える**ことであって、言い換えではない。
#     事実を変えるには出典が要る（この道具の役目ではない）。
# ★★これは「手がかり」であって、判定の道具ではない★★
#   （2026-08-27・運営者から「機械的に無理なことは2AIで判断しろ」）
#   ★止める判断には使わない★＝gather が2AIに
#   「この行には条件・範囲・打ち消しの語があります」と**教える**だけ。
#   ★名簿で意味を判定しようとしたのが間違いだった★
#   （名簿は無限に増えるし、機械には意味が分からない）。
# ★打ち方をすすめる言い方の手がかり★（2026-09-08・運営者の承認）
#   ★止める判断には使わない★＝2AIが記事を読んで決めるための手がかり。
#   ★実データで数えて選んだ★（513件・109機種）。
#   ★「着席」は入れない★＝69件あるが大半が「着席時」＝ふつうの言葉で、
#   機械には区別できない（＝名簿で判定してはいけない型）。
# ★あとで埋めると約束した文の手がかり★（判定には使わない・2026-11-10）
PENDING_MARKS = ("判明次第", "解析待ち", "調査中", "未公開", "未判明", "確認でき次第", "公開され次第",
                 # ★時間がたつと嘘になる言い方★（代役の指摘＝「導入直後」「最新作」「対応する予定」が何か月も残った）
                 "現時点", "導入直後", "最新作", "対応予定", "対応する予定", "反映します", "反映する予定")
# ★日付つきの「いまの状態」★（「2026年4月時点」「2026年5月26日時点」）
_PENDING_RE = __import__("re").compile(r"[0-9]{4}年[0-9]{1,2}月(?:[0-9]{1,2}日)?(?:時点|現在)")

ADVICE_MARKS = (
    "積極的", "しましょう", "してください", "おすすめ",
    "べきです", "したいところ", "即ヤメせず", "狙いたい", "避けたい")

HINT_MARKS = (
    # 打ち消し
    "ない", "なく", "ません", "ませ", "無", "不可", "非",
    # 大小・範囲（★enen2 の「以内」→「以降」が実際に通っていた★）
    "以上", "以下", "未満", "超", "以内", "以降", "以前",
    # 論理（★bandori の「かつ」→「または」が実際に通っていた★）
    "かつ", "または", "もしくは", "および", "ならびに")


def _wording(s: str) -> str:
    """★言い回し★＝数値を伏せた見た目（2026-08-27）。

    これが変われば「言葉づかいが変わった」＝★意味が変わりうる★。
    ★機械はここまで★＝変わったことは分かるが、
    意味が変わったかは分からない。だから2AIに答えさせる。
    """
    # ★符号は伏せない★（2026-08-27・Codexの5回目）
    #   ★直す前は符号ごと伏せていた★ので、
    #   「差枚+500枚」→「差枚-600枚」が同じ見た目になり素通りした。
    import re as _re4
    return _re4.sub(r"\d+(?:\.\d+)?", "#", str(s or ""))


from collections import Counter as _Counter    # noqa: E402


_WORD_RE = None


def _words(s: str) -> list:
    """★内容語★＝漢字・カタカナ・ラテン英字のかたまり。

    ★なぜ要るか（2026-08-27・Codexの指摘1）★
      ★直す前は数値しか見ていなかった★ので、数値が同じなら
      **意味が反対の言い換え**（「500Gです」→「500G以下です」）や、
      **記事に無い事実**（「スマスロAT機」）を書き足せた。
      ＝2AIが誤っても、機械はひとつも止められなかった。
      （★私が今日書いた試験そのものが、その穴を実演していた★）

    ★ひらがなは見ない★＝送り仮名・助詞なので、
    言い換え（「となる」→「となります」）を止めてしまう。
    """
    global _WORD_RE
    if _WORD_RE is None:
        import re as _re
        _WORD_RE = _re.compile(
            r"[\u4e00-\u9fff々〆ヵヶ]+|[\u30a0-\u30ff]+|[A-Za-z]+")
    return _WORD_RE.findall(str(s or ""))


# ★★節を丸ごと消す・表の行を消す★★（2026-10-25・運営者「至急直して」）
#   ★なぜ要るか★＝ダンベルの記事に、出典に無い「スルー回数で天井が短くなる」仕組みが
#   書かれていた。中身が全部その仕組みに依存した節（「CZ間とスルー天井の違い」）と、
#   表の行（「スルー天井」）を、この道具では消せなかった＝★自動タスクは直せず、
#   「次回」と書いて約5週間後へ回していた★。
#   ★守る線は今までと同じ★＝2AIの理由（meaning_why）／消える数字は全部名指し
#   （全部当てたあとの数え直しも通す）／記事の指紋／★場所は逐語で確かめる★
#   （節は見出しが1つだけ一致・行は場所と行まるごとの中身が一致）。
#   ★書く順番★＝ほかの書き換えを元の場所で済ませてから、最後に行→節の順で消す
#   （場所は変更前の記事から組むので、先に消すと後ろがずれる）。
WHOLE_KINDS = ("drop_section", "drop_row")
_FACT_ROW_AT = None


def fact_row_target(where: str):
    """`factTable[2]` の形から行の番号を取り出す（★この形だけ★）"""
    global _FACT_ROW_AT
    if _FACT_ROW_AT is None:
        import re as _re5
        _FACT_ROW_AT = _re5.compile(r"\AfactTable\[(\d+)\]\Z")
    m = _FACT_ROW_AT.match(str(where or ""))
    return int(m.group(1)) if m else None


def _strings_in(o) -> list:
    """読者に出る文字（入れ物の中の文字列）を全部取り出す"""
    out = []
    if isinstance(o, str):
        out.append(o)
    elif isinstance(o, list):
        for x in o:
            out += _strings_in(x)
    elif isinstance(o, dict):
        for k, v in o.items():
            if k in ("type", "badge"):
                continue
            out += _strings_in(v)
    return out


def whole_spot(d: dict, a: dict):
    """★消す節・行を1つに決める★ 返すもの: ((種類, 場所1, 場所2, 決定), 中身) ／ 断る理由（文字列）"""
    if a.get("op") == "drop_section":
        secs = d.get("sections") or []
        hits = [i for i, x in enumerate(secs)
                if isinstance(x, dict) and x.get("title") == a.get("text")]
        if len(hits) != 1:
            return f"消す節が {len(hits)} か所です（見出しが1つだけ一致すること）: {str(a.get('text'))[:30]!r}"
        if len(secs) <= 1:
            return "節が1つも残らなくなります"
        return ("drop_section", hits[0], None, a), secs[hits[0]]
    where = str(a.get("where") or "")
    fr = fact_row_target(where)
    if fr is not None:
        rows = d.get("factTable") or []
        if fr >= len(rows):
            return f"その場所に行がありません: {where!r}"
        row, spot, n = rows[fr], ("drop_row", "fact", fr, a), len(rows)
    else:
        rt = row_target(where)
        if not rt:
            return ("行の場所は factTable[i] か sections[i].tables[j].rows[k] の形で"
                    f"書いてください: {where!r}")
        try:
            rows = d["sections"][rt[0]]["tables"][rt[1]]["rows"]
            row = rows[rt[2]]
        except (IndexError, KeyError, TypeError):
            return f"その場所に行がありません: {where!r}"
        spot, n = ("drop_row", rt[0], (rt[1], rt[2]), a), len(rows)
    if row != a.get("before"):
        return "その場所の行が、決定の before と違います（記事が変わった可能性）"
    if a.get("text") not in [c for c in row if isinstance(c, str)]:
        return "text は、消す行の中のセルの文字そのままにしてください（目印にするため）"
    if n <= 1:
        return "表が空になります（行が1つも残りません）"
    return spot, row


def _apply_whole(d: dict, plan: list) -> None:
    """★最後に行→節の順で消す★（場所は変更前の記事から組んであるので、後ろから消す）"""
    _fact = sorted({bi for k, si, bi, _a in plan if k == "drop_row" and si == "fact"},
                   reverse=True)
    for ri in _fact:
        del d["factTable"][ri]
    _tbl = {}
    for k, si, bi, _a in plan:
        if k == "drop_row" and si != "fact":
            _tbl.setdefault((si, bi[0]), set()).add(bi[1])
    for (si, ti), ris in _tbl.items():
        for ri in sorted(ris, reverse=True):
            del d["sections"][si]["tables"][ti]["rows"][ri]
    for si in sorted({si for k, si, bi, _a in plan if k == "drop_section"}, reverse=True):
        del d["sections"][si]


def whole_conflicts(plan: list) -> str:
    """★消す節・行の中を、同じ決定でほかに触っていないか★（触ったものが消えるのに「直した」と報告しない）"""
    _dsec = {si for k, si, bi, _a in plan if k == "drop_section"}
    _drow = {(si, bi) for k, si, bi, _a in plan if k == "drop_row" and si != "fact"}
    _dtbl = {(si, bi[0]) for (si, bi) in _drow}
    _dfact = {bi for k, si, bi, _a in plan if k == "drop_row" and si == "fact"}
    for k, si, bi, a in plan:
        if k == "drop_section":
            continue
        # ★札は節の中にある★＝消す節の札を同じ決定で直させない（Codexの指摘＝直した札が節ごと消えた）
        if k in ("settei", "settei_in") and si[0] in _dsec:
            return ("消す節の中の札を、同じ決定で直そうとしています"
                    f"（{str(a.get('before') or '')[:24]!r}）／★消すか直すかどちらかにしてください★")
        if k not in OUTSIDE_KINDS and si in _dsec:
            return ("消す節の中を、同じ決定でほかにも直そうとしています"
                    f"（{str(a.get('text') or a.get('before') or '')[:24]!r}）／★消すか直すかどちらかにしてください★")
        if k in ("table_cell", "table_cell_in") and (si, (bi[0], bi[1])) in _drow:
            return f"消す行のセルを、同じ決定で直そうとしています（{a.get('where')}）"
        if k == "split_row" and (si, bi) in _dtbl:
            return "同じ表で「行を分ける」と「行を消す」は一緒にできません（行がずれるため）"
        if k in ("fact", "fact_in") and si in _dfact:
            return "消す基本情報表の行を、同じ決定で直そうとしています"
    return ""


def _simulate(detail: dict, plan: list) -> str:
    """★決定を全部あてたら記事がどうなるか★（書かずに文字列で返す）

    ★書き込みと同じ手順でなければ意味がない★ので、
    実際に書く側（下の `apply_it` の中）と同じ順で当てる。
    """
    import copy
    d = copy.deepcopy(detail)
    dropping = {}
    for kind, si, bi, a in plan:
        if kind == "replace":
            d["sections"][si]["body"][bi] = a["after"]
        elif kind == "replace_in":
            # ★段落の一部だけを直す★（2026-08-30・台帳#512）
            _ln = d["sections"][si]["body"][bi]
            d["sections"][si]["body"][bi] = _ln.replace(
                a["before"], a["after"], 1)
        elif kind in ("table_cell", "table_cell_in"):
            _ti, _ri, _ci = bi
            _row = d["sections"][si]["tables"][_ti]["rows"][_ri]
            _cur = _cell_str(_row[_ci])
            _set_cell(_row, _ci, _cur.replace(a["before"], a["after"], 1)
                      if kind == "table_cell_in" else a["after"], a.get("badge"))
        elif kind == "table_note":
            d["sections"][si]["tables"][bi]["note"] = a["after"]
        elif kind == "table_note_in":
            _nt = d["sections"][si]["tables"][bi]["note"]
            d["sections"][si]["tables"][bi]["note"] = _nt.replace(
                a["before"], a["after"], 1)
        elif kind == "table_label":
            d["sections"][si]["tables"][bi]["label"] = a["after"]
        elif kind == "table_label_in":
            d["sections"][si]["tables"][bi]["label"] = d["sections"][si]["tables"][bi]["label"].replace(
                a["before"], a["after"], 1)
        elif kind in OUTSIDE_KINDS:
            # ★節の外も数え直しに入れる★（2026-08-27・台帳#487）
            #   ★入れないと★＝表の数値を書き換えても「消えた」と気づけない。
            _write_outside(d, kind, si, bi, a["after"],
                           a.get("before") or "")
        elif kind == "drop":
            dropping.setdefault(si, set()).add(bi)
    for si, idxs in dropping.items():
        body = d["sections"][si]["body"]
        d["sections"][si]["body"] = [x for i, x in enumerate(body)
                                     if i not in idxs]
    _apply_whole(d, plan)
    return json.dumps(d, ensure_ascii=False)


def _agreement_problem(slug: str, dec: dict):
    """合意が生きているなら、その合意どおりかを見る（2026-08-27・指摘6）。

    返すもの: 問題があれば説明の文字列 ／ 無ければ None
    ★記録が読めないときは止める★（fail-closed）＝
      読めないことを理由に、合意を素通りさせない。
    """
    # ★★読めないときは止める★★（2026-08-27・Codexの2回目の指摘4）
    #   ★直す前は「読めないなら見ない」＝通していた★
    #   ＝記録の仕組みを壊せば、合意の検査を丸ごと外せた。
    try:
        import repair_journal as _rj
    except Exception as e:                 # noqa: BLE001
        return f"直しの記録の仕組みを読み込めません（{str(e)[:60]}）"
    try:
        rows = _rj.listing()
    except Exception as e:                 # noqa: BLE001
        return f"直しの記録を読めません（{str(e)[:60]}）"
    # ★★壊れた記録が1件でもあれば止める★★（同・指摘4）
    #   壊れた記録は機種が分からないので、
    #   ★この機種の合意が無い、と言い切れない★（安全側へ倒す）。
    _bk = [r for r in rows if r.get("state") == "BROKEN"]
    if _bk:
        return ("直しの記録に読めないものがあります"
                f"（{len(_bk)}件・例: {_bk[0].get('finding_id')}）。"
                "どの機種の合意か分からないので書きません")
    live = [r for r in rows
            if r.get("state") == "AGREED" and str(r.get("slug") or "") == slug]
    if not live:
        return None                        # ★合意が無いなら今までどおり★
    fid = str(dec.get("finding_id") or "")
    if not fid:
        return ("この機種には合意が生きています。"
                "決定ファイルに finding_id を書いてください"
                f"（{live[0].get('finding_id')}）")
    hit = [r for r in live if str(r.get("finding_id")) == fid]
    if not hit:
        return f"その件は、この機種の生きている合意ではありません（{fid}）"
    # ★★決定ファイル全体の指紋で比べる★★（2026-08-27・Codexの3回目の指摘3）
    #   ★直す前は actions だけだった★ので、合意のあとで
    #   `numbers_removed` を**追記**すれば、本来止まる削除を免除できた
    #   （actions は変わっていないので指紋は一致したまま）。
    want = str(hit[0].get("ops_sha256") or "")
    got = _rj.decision_digest(dec)
    if not want:
        return "合意に操作の指紋がありません（古い記録です。取り直してください）"
    if want != got:
        return ("合意した操作と、当てようとしている操作が違います"
                f"（{want[:12]}… → {got[:12]}…）")
    return None


def _guard_problem(slug: str) -> str:
    """★書く直前に担当と合意を確かめる★（通らなければ理由を返す＝何も書かない）

    （2026-09-11・台帳#514／#640）
    ★呼ぶ側にタスク名を名乗らせない★＝記録のほうから引く（`holder_of`）。
    名乗らせると、担当を取っている別のタスクの名前を書くだけで素通りできる。

    ★fail-closed★＝関門を読み込めない・記録が読めないときも書かない。
    """
    try:
        import task_guard as _tg
    except Exception as e:                                   # noqa: BLE001
        return f"関門を読み込めないので書きません: {type(e).__name__}: {e}"
    # ★記録の場所は「呼ぶとき」に読む★＝既定引数は関数を作った時に固まるので、
    #   そのままでは試験が置き換えられず、★通る側を一度も試せない★。
    _sp = getattr(_tg, "STATE_PATH", None)
    try:
        who = _tg.holder_of(slug, _sp)
    except Exception as e:                                   # noqa: BLE001
        return f"担当の記録を読めないので書きません: {type(e).__name__}: {e}"
    if not who:
        return (f"{slug} の担当を取っていません"
                "（task_guard.py claim で担当を取ってから書いてください）")
    # ★★合意（AGREED）を通らずには書けない★★（2026-09-11・Codexの指摘P1）
    #   ★直す前★＝`before_write` は担当記録に decision_finding があるときだけ
    #   合意を見るので、`--decision` なしで担当を取れば
    #   ★合意していなくても書けた★（CLAUDE.mdの記述と食い違っていた）。
    #   ★本番は --decision 付きで担当を取る★（更新タスクの手順書1184行）ので、
    #   必須にしても毎朝のタスクは止まらない。
    _fid = str(who.get("decision_finding") or "")
    if not _fid:
        return (f"{slug} は「見つけたもの」を指さずに担当しています"
                "（claim --decision <finding_id> で担当を取り直してください。"
                "2AIの合意（AGREED）を通らずには書けません）")
    try:
        _tg.before_write(who["task"], slug, _sp,
                         finding=_fid)
    except Exception as e:                                   # noqa: BLE001
        return f"まだ書いてよい状態ではありません: {e}"
    return ""


class _StopWrite(ValueError):
    """★意図して書き込みを止めた★（ほかの失敗と取り違えないための型）

    ★なぜ型を分けるか★（2026-09-18・Codexの指摘）＝
    `ValueError` のまま広く捕まえると、ファイルを置き換えたあとの失敗まで
    飲み込んで「記事は変わったのに書いていない」と誤って報告し得る。
    """


def apply_decision(path: str, apply_it: bool = False, *,
                   guard: bool = True) -> dict:
    """2AIが決めたとおりに直す（★消す・言い換えるだけ★）。"""
    dec = _load_decision(path)
    try:
        slug = _check_slug(dec["slug"])
    except ValueError as e:
        return {"slug": str(dec.get("slug"))[:40], "problems": [str(e)]}
    p = os.path.join(DETAILS, slug + ".json")
    if not os.path.isfile(p):
        return {"slug": slug, "problems": ["記事データがありません"]}
    d = _sj.read_json(p, expect=dict)
    raw = io.open(p, encoding="utf-8").read()

    result = {"slug": slug, "done": [], "problems": []}

    # ★判断したときから記事が変わっていないか★
    import hashlib
    want = str(dec.get("source_sha256") or "")
    got = hashlib.sha256(raw.encode("utf-8").replace(b"\r\n", b"\n")).hexdigest()
    # ★空はもう来ない（_load_decision が断る）が、念のため不一致として扱う★
    if want != got:
        result["problems"].append(
            f"判断したときから記事が変わっています（{want[:12]}… → {got[:12]}…）")
        return result

    # ★★公式が否定した噂の行（取り消し線つき）には触らない★★（2026-11-05・Codex review289）
    #   言い換えで取り消し線だけ外すと、否定された噂が「未確認の噂」に戻って読者に出る。
    #   ★その行は rumor_verdict.py だけが扱う★（判定は rumor_format の1か所）。
    import rumor_format as _rfm
    for a in dec["actions"]:
        _tp = _rfm.touches_denied(d, [a.get("before"), a.get("text"), a.get("after")])
        if _tp:
            result["problems"].append(_tp)
            return result

    # ★★合意が生きている機種は、その合意どおりにしか書けない★★
    #   （2026-08-27・Codexの指摘6）
    #   ★直す前は、合意した中身と当てる中身を結ぶものが無かった★ので、
    #   無害な合意を取っておいて、同じ機種へ**まったく別の書き換え**を
    #   当てられた（途中の関所は「合意済みか」しか見ない）。
    #   ★合意が無い機種は今までどおり★（新台の経路などは変わらない）。
    _b = _agreement_problem(slug, dec)
    if _b:
        result["problems"].append(_b)
        return result

    # ★サイトがこの機種について公開しているもの全部★（数値の出どころを照合する的）
    published = raw + "\n" + json.dumps(_machine_row(slug), ensure_ascii=False)

    _dup_ok = []          # ★機械が「重複」と認めて通した消し方★
    for a in dec["actions"]:
        # ★強さの印は、札のセルを名指しした書き換えだけ★（ほかで書くと黙って捨てられるので断る）
        if "badge" in a and not (a["op"] == "replace" and cell_target(str(a.get("where") or ""))):
            result["problems"].append(
                "強さの印（badge）は、札のセルを where で名指しした replace にだけ書けます")
            return result
        if a["op"] == "replace":
            # ★★検査するのは「変更を含む一文」★★（2026-08-30・台帳#512）
            #   部分文字列は「場所の特定」にだけ使う。
            #   ★span だけを見ると、数値を含まない書き換えで
            #     係り先を黙って変えられる★（Codexが実例で示した）。
            _cb, _ca, _why = check_range(d, a)
            if _why:
                result["problems"].append(_why + f": {a['before'][:34]!r}")
                return result
            a = dict(a)                 # ★元の決定は書き換えない★
            a["before"], a["after"] = _cb, _ca
            nb, na = _numbers(a["before"]), _numbers(a["after"])
            # ★★意味の判断は2AIがする。機械は止めない★★（2026-09-25・運営者の方針）
            #   ＞ 既定は2AI。機械は不都合が起きたときだけ足す
            #   ★外したもの★＝数値の入れ替えの判定／記事に無い言葉／
            #   数値の前後の言い回しの一字一句一致。どれも機械が意味を判定して
            #   ★2AIが合意した直しを止めていた★（実例＝モンキーターンVの合意が
            #   9日間書けず、その機種の直しが全部止まっていた）。
            #   ★残すもの★＝出どころの逐語がサイトに在る／足す数値がその逐語に在る
            #   （数字を作らない）／言い回しが変わるなら2AIの理由を記録する。
            # ★★言い回しが変わるなら、2AIが「意味は変わらない」と言うこと★★
            #   （2026-08-27・運営者から「機械的に無理なことは2AIで判断しろ」）
            #   ★機械には意味が分からない★＝
            #   「650G以内」→「650G以降」が意味の反転かどうかは判定できない。
            #   ★機械は「言い回しが変わった」ことだけを見つけて、
            #     2AIに答えさせ、その理由を記録に残す★。
            #   （理由の中身は機械が判定しない＝それは意味の判断だから）
            if _wording(a["before"]) != _wording(a["after"]):
                _mw = str(a.get("meaning_why") or "").strip()
                if len(_mw) < 15:
                    result["problems"].append(
                        "言い回しが変わる書き換えです。"
                        "意味が変わらない理由を meaning_why に書いてください"
                        "（2AIで判断して記録に残すため・15字以上）: "
                        f"{a['before'][:24]!r} → {a['after'][:24]!r}")
                    return result
                result.setdefault("meaning_judged", []).append(
                    {"before": a["before"][:60], "after": a["after"][:60],
                     "why": _mw[:120], "by": list(dec.get("decided_by") or [])})
            if nb != na:
                # ★★数値が変わる言い換えは、出どころを言えたときだけ受け取る★★
                #   （2026-08-22・運営者の指摘「台帳に回すな　その場で解決しろ」）
                #
                #   ★これが無かったせいで起きたこと★＝
                #   goji_eva の「当サイトの狙い目」に何ゲームから狙うかが
                #   書かれておらず、2AIは直せずに**台帳へ落とした**。
                #   ところが machines.json には
                #     strategy: 等価640G〜（状況不問） / リセット時360G〜
                #   と★サイト自身の狙い目が既に載っていた★。
                #   ＝数値を作る話ではなく、サイトの中で閉じた食い違いだった。
                #
                #   ★受け取る条件★＝決定が `numbers_from` に**逐語**を書き、
                #     ①その逐語が、この機種についてサイトが公開しているもの
                #       （記事データ＋機種データ）に**そのまま**あること
                #     ②足す数値が、その逐語の中に全部あること
                #   ＝★機械は「どこから来た数値か」だけを確かめる★。
                #     どれを載せるかは2AIが決める（機械は判断しない）。
                # ★★出どころは「主張の形」でも渡せる★★（2026-08-30・台帳#513）
                #   ★短く切った逐語では条件落ちを止められない★ため。
                _claims = a.get("claims_from")
                if _claims:
                    _cw = check_claims(_claims, published)
                    if _cw:
                        result["problems"].append(_cw)
                        return result
                src = a.get("numbers_from")
                # ★★出どころは「2AIが独立2出典で確定させた記録」でもよい★★（2026-10-29・運営者
                #   「2AIで書くもの決めて載せられないの？」）＝記事にまだ無い正しい値（magireco の
                #   設定2〜5の機械割）を、消すことしかできなかった。確定値の記録は、2社の出典の逐語が
                #   本当にそのページにあるかを機械が照合済みで、判断者の組も揃っている。
                #   ★見るのはこの機種の記録だけ・項目名は完全一致★（読めなければ断る＝数字を作らない）
                _cf = a.get("numbers_from_confirmed")
                _from_conf = False
                if _cf and not src:
                    src = confirmed_source(str(dec.get("slug") or ""), _cf)
                    if src is None:
                        result["problems"].append(
                            f"確定値の記録に {_cf!r} がありません（この機種の confirmed_values に"
                            "独立2出典で記録してから使ってください）")
                        return result
                    _from_conf = True
                # ★★ポチポチくんの控え（独立2出典で照合済みの設定別の確率）も出どころにできる★★（2026-11-07）
                _pk = a.get("numbers_from_pochipochi")
                _from_pochi = False
                if _pk and not src:
                    src = pochipochi_source(str(dec.get("slug") or ""), _pk)
                    if src is None:
                        result["problems"].append(
                            f"ポチポチくんの控えに {_pk!r} がありません（この機種の pochipochi.json に"
                            "独立2出典で記録されている rateKey だけ使えます）")
                        return result
                    _from_conf = _from_pochi = True
                if not src and not _claims:
                    result["problems"].append(
                        f"数値が変わる言い換えには出どころが要ります"
                        f"（numbers_from の逐語か claims_from の主張か numbers_from_confirmed で）"
                        f": {a['before'][:34]!r}")
                    return result
                if _claims and not src:
                    src = _claims[0]["source"]
                if not _from_conf and src not in published:
                    result["problems"].append(
                        f"出どころの逐語が、この機種の公開データに見つかりません: "
                        f"{src[:44]!r}")
                    return result
                # ★足す数値は、出どころの逐語の中に全部あること（数字を作らない）★
                #   ★数え上げで見る★（2026-08-28・Codexの9回目）＝集合だと
                #   「同じ値が1件増える」変更が見えない。
                # ★ループの名前に p を使わない★（2026-08-29・台帳#500）＝
                #   `p` は記事ファイルの置き場所と同じ名前。
                # ★同上＝数え上げで見る★（2026-08-28・Codexの9回目）
                _cn = _Counter(nb)
                added = []
                for n in na:
                    if _cn.get(n):
                        _cn[n] -= 1
                    elif n not in added:
                        added.append(n)
                added = sorted(added)
                missing = [n for n in added if n not in _numbers(src)]
                if missing:
                    result["problems"].append(
                        "出どころに無い数値を足そうとしています: "
                        + " / ".join(missing[:4]))
                    return result
        if a["op"] == "split_row":
            # ★★潰れた行を分ける★★（2026-09-01・Codexの助言）
            #   ★文字は1つも増やさない★＝元のセル == 分けたセルをつないだもの。
            #   ★ただし対応（どの札がどの示唆か）は新しく決めている★ので、
            #   2AIの理由（meaning_why）は必須。
            _mw = str(a.get("meaning_why") or "").strip()
            if len(_mw) < 15:
                result["problems"].append(
                    "行を分けるときは、なぜ分けてよいかを meaning_why に"
                    "書いてください（15字以上）")
                return result
            _at = row_target(str(a.get("where") or ""))
            if not _at:
                result["problems"].append(
                    "行の場所は sections[i].tables[j].rows[k] の形で"
                    f"書いてください: {a.get('where')!r}")
                return result
            _si2, _ti2, _ri2 = _at
            try:
                _row = d["sections"][_si2]["tables"][_ti2]["rows"][_ri2]
            except (IndexError, KeyError, TypeError):
                result["problems"].append(
                    f"その場所に行がありません: {a.get('where')!r}")
                return result
            if _row != a["before"]:
                result["problems"].append(
                    "その場所の行が、決定の before と違います"
                    "（記事が変わった可能性）")
                return result
            _new_rows, _why3 = split_row_plan(_row, a["after"],
                                              str(a.get("sep") or ""))
            if _why3:
                result["problems"].append(_why3)
                return result
            continue
        if a["op"] == "drop_sentence":
            # ★★要素の中の一文だけを落とす★★（2026-09-01・Codexの助言）
            #   ★`_shape()` を全体的に緩めない★ための専用の操作。
            #   完全な一文を落とすので、★残る文の中の係り先は動かない★。
            _t = str(a.get("text") or "")
            _mw = str(a.get("meaning_why") or "").strip()
            if len(_mw) < 15:
                result["problems"].append(
                    "文を落とすときは、なぜ落としてよいかを meaning_why に"
                    f"書いてください（15字以上）: {_t[:34]!r}")
                return result
            _named = _named_numbers(dec) | {str(x.get("n")) for x in (dec.get("numbers_removed") or [])
                      if isinstance(x, dict)}
            _miss_n = [n for n in _numbers(_t) if n not in _named]
            if _miss_n:
                result["problems"].append(
                    "落とす文の数値は、すべて numbers_removed に理由つきで"
                    "名指ししてください: " + " / ".join(sorted(set(_miss_n))[:6]))
                return result
            _where = str(a.get("where") or "")
            _cands = [x for x in _elems(d, _where)
                      if isinstance(x, str)
                      and not drop_sentence_from(x, _t)[1]]
            if len(_cands) != 1:
                result["problems"].append(
                    f"落とせる場所が {len(_cands)} か所です"
                    f"（where で絞ってください）: {_t[:34]!r}")
                return result
            continue
        if a["op"] == "drop_line":
            # ★★誤りだと2AIが判断した段落を消す★★（2026-08-30・運営者の指示）
            #   ★`drop` との違い★＝重複でなくてよい。そのぶん条件を厳しくする。
            _t = str(a.get("text") or "")
            _mw = str(a.get("meaning_why") or "").strip()
            if len(_mw) < 15:
                result["problems"].append(
                    "段落を消すときは、なぜ消してよいかを meaning_why に"
                    f"書いてください（15字以上）: {_t[:34]!r}")
                return result
            # ★消す行の数値は、すべて名指しで理由を書くこと★
            #   （「同じ数値が他所にある」だけでは免除しない＝Codexの助言）
            _named = _named_numbers(dec) | {str(x.get("n")) for x in (dec.get("numbers_removed") or [])
                      if isinstance(x, dict)}
            _miss_n = [n for n in _numbers(_t) if n not in _named]
            if _miss_n:
                result["problems"].append(
                    "消す段落の数値は、すべて numbers_removed に理由つきで"
                    "名指ししてください: " + " / ".join(sorted(set(_miss_n))[:6]))
                return result
            _hits = [ln for sec in (d.get("sections") or [])
                     for ln in (sec.get("body") or []) if ln == _t]
            if len(_hits) != 1:
                result["problems"].append(
                    f"消す段落が {len(_hits)} か所です。1つに定まりません: "
                    f"{_t[:34]!r}")
                return result
            for sec in (d.get("sections") or []):
                body = sec.get("body") or []
                if _t in body and len([x for x in body if x != _t]) == 0:
                    result["problems"].append(
                        f"その節が空になります: {sec.get('title')!r}")
                    return result
            result.setdefault("removed_lines", []).append(
                {"text": _t, "why": str(a.get("why") or "")[:200],
                 "meaning_why": _mw[:200]})
            continue
        if a["op"] in WHOLE_KINDS:
            _mw = str(a.get("meaning_why") or "").strip()
            if len(_mw) < 15:
                result["problems"].append(
                    "節や行を丸ごと消すときは、なぜ消してよいかを meaning_why に"
                    f"書いてください（15字以上）: {str(a.get('text'))[:34]!r}")
                return result
            _ws = whole_spot(d, a)
            if isinstance(_ws, str):
                result["problems"].append(_ws)
                return result
            _body_txt = "\n".join(_strings_in(_ws[1]))
            # ★中の数値は、すべて名指しで理由を書くこと★（drop_line と同じ線）
            _named = _named_numbers(dec) | {str(x.get("n")) for x in (dec.get("numbers_removed") or [])
                      if isinstance(x, dict)}
            _miss_n = [n for n in _numbers(_body_txt) if n not in _named]
            if _miss_n:
                result["problems"].append(
                    "消す節・行の数値は、すべて numbers_removed に理由つきで"
                    "名指ししてください: " + " / ".join(sorted(set(_miss_n))[:6]))
                return result
            result.setdefault("removed_lines", []).append(
                {"text": json.dumps(_ws[1], ensure_ascii=False),
                 "why": str(a.get("why") or "")[:200], "meaning_why": _mw[:200]})
            continue
        if a["op"] == "drop":
            # ★★消すことで「どちらが正解か」を選んでしまう場合は受け取らない★★
            #   （2026-08-21・Codexの設計レビュー）
            #   ★指摘の要点★＝
            #     「500Gと600Gが矛盾している」とき 500G だけ消せば、
            #     ★600G を正解扱いしたことになる★。
            #     出典を見ずにそれを決めてはいけない。
            #
            #   ★許すのは「同じ事実が記事のどこかに残る」削除だけ★
            #     ＝重複を1つにするだけなら、どちらが正解かは選んでいない。
            #
            #   見方＝消す行に出てくる数値が、消したあとの記事にも
            #   すべて残っているか。1つでも消えるなら受け取らない。
            # ★★消すときも「どの言葉に付いた数値か」で見る★★
            #   （2026-08-27・Codexの5回目の指摘2）
            #   ★直す前は裸の数字で見ていた★ので、
            #   「通常時の天井は500G」を消しても
            #   「リセット時の天井は500G」が残れば通った＝別の事実が消える。
            # ★★丸ごと同じ要素がもう1つあるときだけ、機械が通す★★
            #   （2026-08-27・Codexの6回目の指摘2・3）
            #   ★直す前は「数値を伏せた部分一致」だった★ので、
            #     ・「通常時の天井は500G」を消しても
            #       「通常時の天井は600G」が残れば通った（600Gを正解扱い）
            #     ・数値のない文は検査を素通りしていた
            #   ★数値の有無に関係なく見る★／★表記違いは2AIへ回す★
            nums = [a["text"]]
            if True:
                # ★★読者に出る要素を数える★★（2026-08-27・Codexの6回目）
                #   ★記事のJSON全体への部分一致では見誤る★＝
                #   別の文の一部にたまたま含まれていても
                #   「残っている」に見えた。
                # ★同じ入れ物の中で2つ以上あるときだけ★（2026-08-27）
                lost = [] if _dup_count(d, a["text"]) >= 2 else nums
                _dw0 = str(a.get("meaning_why") or "").strip()
                if not lost and len(_dw0) < 15:
                    # ★★機械が「重複」と認めた消し方を覚えておく★★
                    #   （2026-08-28・Codexの10回目の指摘1）
                    #   計画ができたあとに「1つ以上残るか」を確かめるため。
                    # ★★1件ごとに覚える★★（2026-08-28・Codexの11回目）
                    #   ★直す前は「文面」で覚えていた★ので、
                    #   同じ文の2件目に2AIが理由を書いても、
                    #   1件目と同じ文面なので機械扱いのままで、
                    #   ★「理由を書けば通る」と案内しているのに通らなかった★。
                    _dup_ok.append(id(a))
                elif not lost:
                    # ★正しい理由が付いた消し方は、2AIの側★（記録に残す）
                    result.setdefault("meaning_judged", []).append(
                        {"drop": a["text"][:60], "why": _dw0[:120],
                         "by": list(dec.get("decided_by") or [])})
                if lost:
                    # ★★機械で「重複だ」と言い切れないときは2AIへ★★
                    #   （2026-08-27・Codexの5回目の指摘2）
                    #   ★直す前は裸の数字で見ていた★ので、
                    #   「通常時の天井は500G」を消しても
                    #   「リセット時の天井は500G」が残れば通った
                    #   ＝別の事実が消えていた。
                    #   ★機械は「同じ言葉に付いた同じ数値が残るか」までしか
                    #     分からない★ので、残らないなら2AIが理由を書く。
                    _dw = str(a.get("meaning_why") or "").strip()
                    if len(_dw) < 15:
                        result["problems"].append(
                            "まったく同じ文が他にありません: "
                            + " / ".join(x[:40] for x in lost[:2])
                            + "（まったく同じ文の重複なら機械が通します。"
                            "言い方が違うだけの重複なら、"
                            "なぜ消してよいかを meaning_why に"
                            "書いてください・15字以上）")
                        return result
                    result.setdefault("meaning_judged", []).append(
                        {"drop": a["text"][:60], "why": _dw[:120],
                         "by": list(dec.get("decided_by") or [])})
                    # ★最後の数え直しは免除しない★（2026-08-27）
                    #   ★免除したら、重複を「両方」消して値が丸ごと消える
                    #     決定が通った★（実際に通った）。
                    #   1件ずつの検査は「別の事実を消していないか」、
                    #   最後の数え直しは「値が記事から消えていないか」で
                    #   ★役割が違う★。

    # 実際にあたるかを先に全部確かめる（1件でも外れたら何もしない）
    plan = []
    _used_drop = set()          # ★もう消すと決めた行★（同じ行を2度指さない）
    for a in dec["actions"]:
        hit = False
        # ★★同じ文字列が2か所にあるなら、どちらかを言わせる★★
        #   （2026-08-27・Codexの指摘4）
        #   ★直す前は本文が先に当たった★ので、
        #   「表を直したい」決定が**本文のほうを書き換えて**いた
        #   ＝誤った表が残り、正しい本文が変えられる（実際に再現した）。
        where = str(a.get("where") or "")
        # ★行を分けるときは、行そのものを指す形を使う★（2026-09-01）
        #   例: sections[6].tables[0].rows[5]
        if a["op"] == "split_row" and row_target(where):
            pass
        elif a["op"] in WHOLE_KINDS:
            # ★場所は whole_spot が逐語で確かめて決める★（上の検査で通っている）
            plan.append(whole_spot(d, a)[0])
            continue
        # ★表のセルを指す形★（2026-09-18・台帳#698）
        elif a["op"] == "replace" and cell_target(where):
            pass
        # ★本文の段落を節と番号で指す形★（2026-11-05）＝言い換えのときだけ
        elif a["op"] == "replace" and body_target(where):
            pass
        # ★設定示唆の札の行を節と番号で指す形★（2026-12-05）＝言い換えのときだけ
        elif a["op"] == "replace" and settei_target(where):
            pass
        elif where and where not in ("body", "table_note", "table_label",
                                     "fact", "summary", "lead", "settei"):
            result["problems"].append(f"直す場所の指定が不明です: {where!r}")
            return result
        if a.get("op") == "replace":
            spots = _where_hits(d, a.get("before"), settei=(where == "settei"))
            if where and (cell_target(where) or body_target(where) or settei_target(where)):
                # ★セル・本文の段落は1か所を名指ししている★＝場所は確定しているので、
                #   ここで数えない（同じ文字が他所にあっても、直すのはそのセル）
                spots = []
            elif where:
                # ★場所を言っていても、その場所に2つあるなら決められない★
                _kind = {"body": "本文", "table_note": "表の注記", "table_label": "表の小見出し",
                         "fact": "基本情報表", "summary": "要約ボックス",
                         "lead": "リード文", "settei": "設定示唆の札"}[where]
                spots = [s for s in spots if s == _kind]
            if len(spots) > 1:
                result["problems"].append(
                    "同じ文字が" + "・".join(sorted(set(spots)))
                    + "に" + str(len(spots))
                    + "か所あります。どれを直すか決められません"
                    "（場所を where で絞る／同じ行が2つあるなら drop で"
                    "1つ消してください）")
                return result
        # ★消す先は `drop_spot` が決める★（許可の判定と同じ場所を見る）
        # ★★同じ行を2度指さない★★（2026-08-28・Codexの9回目の指摘2）
        #   ★直す前は毎回もとの記事から探していた★ので、
        #   同じ「消す」を2件並べると両方が同じ行を指し、
        #   ★2件やったと報告して1件しか消さなかった★（自分で再現した）。
        if a["op"] == "split_row":
            _at2 = row_target(str(a.get("where") or ""))
            plan.append(("split_row", _at2[0], _at2[1], dict(a, _ri=_at2[2])))
            hit = True
        if a["op"] == "drop_sentence":
            # ★落とせる要素はさっきの検査で1つに定まっている★
            _tgt = [x for x in _elems(d, where)
                    if isinstance(x, str)
                    and not drop_sentence_from(x, a["text"])[1]]
            _new, _why2 = drop_sentence_from(_tgt[0], a["text"])
            if _why2:
                result["problems"].append(_why2)
                return result
            # ★言い換えとして扱う★＝書き込みの経路は既にあるものを使う
            _syn = dict(a, op="replace", before=_tgt[0], after=_new)
            got = _outside_plan(d, _syn, where)
            if got:
                plan.append(got)
                hit = True
            else:
                for si, sec in enumerate(d.get("sections") or []):
                    body = sec.get("body") or []
                    for bi, line in enumerate(body):
                        if line == _tgt[0]:
                            plan.append(("replace", si, bi, _syn))
                            hit = True
                            break
                    if hit:
                        break
        if a["op"] == "drop_line" and (not where or where == "body"):
            for si, sec in enumerate(d.get("sections") or []):
                body = sec.get("body") or []
                for bi, line in enumerate(body):
                    if line == a["text"]:
                        plan.append(("drop", si, bi, a))
                        hit = True
                        break
                if hit:
                    break
        if a["op"] == "drop" and (not where or where == "body"):
            _sp = drop_spot(d, a["text"], used=_used_drop)
            if _sp:
                _used_drop.add(_sp)
                plan.append(("drop", _sp[0], _sp[1], a))
                hit = True
        for si, sec in enumerate(d.get("sections") or []):
            if hit:
                break
            if where and where not in ("body", "table_note", "table_label") \
                    and not cell_target(where) and not body_target(where):
                break
            # ★★本文の段落を名指ししたら、その節のその段落だけを見る★★（2026-11-05）＝
            #   別の節の同じ文字を書き換えない。表の注記・セルも探さない
            _bt = body_target(where) if a["op"] == "replace" else None
            if _bt:
                if si != _bt[0]:
                    continue
                _bl = (sec.get("body") or [])
                _line = (_bl[_bt[1]] if isinstance(_bl, list) and _bt[1] < len(_bl)
                         else None)
                if isinstance(_line, str) and _line == a["before"]:
                    plan.append(("replace", si, _bt[1], a))
                    hit = True
                elif isinstance(_line, str) and a["before"] \
                        and _line.count(a["before"]) == 1:
                    plan.append(("replace_in", si, _bt[1], a))
                    hit = True
                break
            # ★★セルを名指ししたら、本文と注記は探さない★★（2026-10-29・Codex review 3fe0c78e の2）＝
            #   本文に同じ文字があると本文のほうが先に当たり、札は元のまま「直した」と報告していた
            body = [] if cell_target(where) else (sec.get("body") or [])
            for bi, line in enumerate(body):
                if not isinstance(line, str):
                    continue
                if a["op"] == "replace" and line == a["before"]:
                    plan.append(("replace", si, bi, a))
                    hit = True
                    break
                # ★段落の一部だけを直す★（2026-08-30・台帳#512）
                #   ★検査は check_range が一文に広げて済ませてある★
                if a["op"] == "replace" and where == "body" \
                        and a["before"] and line.count(a["before"]) == 1:
                    plan.append(("replace_in", si, bi, a))
                    hit = True
                    break
            if hit:
                break
            # 表の注記も見る
            if where == "body":
                continue
            # ★★表のセルも直せるようにする★★（2026-09-18・台帳#698）
            #   ★直す前は本文・注記・基本情報表・要約ボックス・リード文だけ★＝
            #   **表のセルにある事実は、更新タスクから一切直せなかった**
            #   （実測＝86記事・1,724セル）。
            #   基本スペックを表へ移した機種ほど直せない、という状態だった。
            #   ★どのセルかは `where` で言わせる★（同じ文字が他にもあるため）
            #   例: "sections[1].tables[0].rows[7][1]"
            _cp = (cell_plan(sec, si, where, a.get("before") or "")
                   if a["op"] == "replace" else None)
            if _cp:
                _bp = badge_problem(a, sec["tables"][_cp[1][0]]["rows"][_cp[1][1]][_cp[1][2]])
                if _bp:
                    result["problems"].append(_bp)
                    return result
                plan.append((_cp[0], si, _cp[1], a))
                hit = True
                break
            if cell_target(where):
                continue
            for ti, tbl in enumerate(sec.get("tables") or []):
                if a["op"] == "replace" and tbl.get("note") == a["before"]:
                    plan.append(("table_note", si, ti, a))
                    hit = True
                    break
                # ★注記の一部だけを直す★（2026-08-30・台帳#512）
                if a["op"] == "replace" and where == "table_note" \
                        and a["before"] and isinstance(tbl.get("note"), str) \
                        and tbl["note"].count(a["before"]) == 1:
                    plan.append(("table_note_in", si, ti, a))
                    hit = True
                    break
                # ★表の小見出しは、場所を言ったときだけ（table_label）★
                if a["op"] == "replace" and where == "table_label" \
                        and isinstance(tbl.get("label"), str) and a["before"]:
                    if tbl["label"] == a["before"]:
                        plan.append(("table_label", si, ti, a))
                        hit = True
                        break
                    if tbl["label"].count(a["before"]) == 1:
                        plan.append(("table_label_in", si, ti, a))
                        hit = True
                        break
            if hit:
                break
        if not hit:
            # ★節の外（基本情報表・要約ボックス・リード文）も見る★（台帳#487）
            got = None if where in ("body", "table_note", "table_label") \
                else _outside_plan(d, a, where)
            if got:
                plan.append(got)
                hit = True
        if not hit:
            result["problems"].append(
                f"実データに無い行です（記事が変わった可能性）: "
                f"{(a.get('text') or a.get('before'))[:44]!r}")
            return result

    # ★★重複として通した消し方は、同じ節に1つ以上残ること★★
    #   （2026-08-28・Codexの10回目の指摘1／自分で再現した）
    #   ★1件ずつの検査は変更前の記事を見ている★ので、
    #   同じ「消す」を並べれば全部そろって許可され、
    #   ★事実が記事から丸ごと消えた★（数値の無い文は最後の数え直しも素通り）。
    _plan_drop = {}
    for _k, _si, _bi, _a in plan:
        if _k == "drop" and id(_a) in _dup_ok:
            _plan_drop[(_si, _a["text"])] = \
                _plan_drop.get((_si, _a["text"]), 0) + 1
    for (_si, _tx), _n in _plan_drop.items():
        _body = ((d.get("sections") or [])[_si] or {}).get("body") or []
        _have = sum(1 for x in _body if x == _tx)
        if _have - _n < 1:
            result["problems"].append(
                f"同じ文を全部消そうとしています（{_have}件のうち{_n}件）: "
                f"{_tx[:40]!r}"
                "（重複を1つにするだけなら通します。"
                "本当に全部消してよいなら、なぜかを meaning_why に"
                "書いてください）")
            return result

    # ★セクションが空にならないこと★
    dropping = {}
    for kind, si, bi, _a in plan:
        if kind == "drop":
            dropping.setdefault(si, set()).add(bi)
    for si, idxs in dropping.items():
        n = len(d["sections"][si].get("body") or [])
        if len(idxs) >= n:
            result["problems"].append(
                f"「{d['sections'][si].get('title')}」が空になります")
            return result

    # ★★全部やったあとで数値が消えていないか★★（2026-08-22・実データで穴を発見）
    #   ★1件ずつ見るだけでは足りなかった★＝
    #   重複した2行を**両方**消す決定を出すと、
    #   どちらの行も「単体では、もう片方に同じ数値が残る」ので通ってしまい、
    #   ★結果としてその数値が記事から丸ごと消える★。
    #   実際 goji_eva で「700G＋α・5回・360G」が全部消える決定が通った。
    #   → ★決定を全部あてた後の姿で数え直す★。
    after_all = _simulate(d, plan)
    # ★数値は token で比べる★（部分一致だと「97.7」の中の「7」に当たる）
    # ★★組で数え直す★★（2026-08-27・Codexの5回目）
    #   裸の数字だと「別の言葉に付いた同じ数値」で消失を見逃す。
    # ★ここは「値が記事から丸ごと消えていないか」を見る★（2026-08-27）
    #   ★組で見ない★＝2AIが「同じ内容だ」と判断した重複の削除まで止まる。
    #   「別の事実を消していないか」は、1件ずつの検査（同じ文が残るか）の役。
    lost_pairs = sorted({("", n) for n in _numbers(raw)}
                        - {("", n) for n in _numbers(after_all)})
    lost = [n for _, n in lost_pairs]
    # ★消えてよい数値は、決定が1つずつ理由つきで名指ししたものだけ★
    #   （2026-08-22。goji_eva の「6.4割」＝640÷1000 の派生表現で、
    #    実際の天井は 1000G+α なので厳密な割合ではなかった。
    #    ★出典から取った事実ではなく、当サイトが計算した値★なので消せる。
    #    ★機械にはその区別が付かない★ので、2AIに名指しさせて記録に残す）
    ok_to_lose = {}
    for item in dec.get("numbers_removed") or []:
        if isinstance(item, dict) and item.get("n") and item.get("why"):
            ok_to_lose[str(item["n"])] = item["why"]
            ok_to_lose.setdefault(_strip_kana(str(item["n"])), item["why"])
    # ★名指しは単位を書かなくても効く★（2026-08-27）
    #   数値の見方を「単位ごと」に変えたので、
    #   決定が「6.4」と名指ししていても「6.4割」に当たるようにする。
    #   ★別の数値には当てない★＝続きが数字や小数点なら別物
    #   （6.4 が 6.44 に当たらないように）。
    def _excused(pair) -> bool:
        """名指し（数値）と、2AIが判断した削除の分を許す。

        ★数値の部分で照らす★（2026-08-27）＝組にしたので
        「天井1000G」のような形になり、「1000」の名指しが当たらなくなっていた。
        """
        _w, num = pair
        for n in ok_to_lose:
            if num == n:
                return True
            if num.startswith(n) and not num[len(n):len(n) + 1].isdigit() \
                    and num[len(n):len(n) + 1] != ".":
                return True
        return False

    still = [n for w, n in lost_pairs if not _excused((w, n))]
    if still:
        result["problems"].append(
            "全部やると記事から無くなる数値があります: " + " / ".join(still[:6])
            + "（重複を1つにするだけなら消えないはずです。"
            "消してよいなら numbers_removed に理由つきで名指ししてください）")
        return result
    for n, why in ok_to_lose.items():
        result.setdefault("removed_numbers", []).append({"n": n, "why": why})

    # ★★行が増える操作と、同じ表のセル直しは同時にやらない★★
    #   （2026-09-18・Codexの指摘／台帳#698）
    #   ★場所（行番号）は**変更前の記事**から組む★のに、書き込みは順番に当てる。
    #   同じ表で `split_row` が先に走ると行が増え、後ろの行がずれる。
    #   ★書く直前の照合だけでは足りない★＝ずれた先のセルが**たまたま同じ文字**なら
    #   照合を通ってしまい、★挿入された別のセルを書き換える★。
    #   ★ここで断る★＝見るだけのときも同じ答えになる（書く時だけ落ちない）。
    _splits = {}
    _cells = {}
    for _k, _si, _bi, _a in plan:
        if _k == "split_row":
            _splits.setdefault((_si, _bi), []).append(int(_a.get("_ri", 0)))
        elif _k in ("table_cell", "table_cell_in"):
            _cells.setdefault((_si,) + tuple(_bi), []).append(_a)
    # ★同じ表を2回は分けられない★（2026-09-18・Codexの6回目）
    #   ★1回目が行を増やすと、2回目の行番号がずれる★＝
    #   ずれた先がたまたま同じ文字なら、分ける検査も通って
    #   **挿入された行のほうを分けてしまう**（本来の行は残る）。
    for _key, _ris in _splits.items():
        if len(_ris) > 1:
            result["problems"].append(
                f"同じ表で「行を分ける」を2回以上はできません（行 {sorted(_ris)}）"
                "／★1回目で行がずれるので、1回ずつ決め直してください★")
            return result
    # ★★同じ場所を2回は直せない★★（2026-09-18・Codexの6回目＋自分で確かめた）
    #   ★計画はどれも「変更前の記事」から組まれる★ので全部通ってしまう。
    #   ・セル … 書くときに2件目が「中身が変わっている」で止まる
    #            ＝**見るだけでは成功、書くと失敗**という食い違い
    #   ・本文 … ★黙って2件目だけが効く★のに「2件やりました」と報告する
    #            （自分で再現した＝「前 対象 行です。」に2件当てると「前です。」）
    #   ★セルだけの問題ではない★ので、場所の種類を問わず断る。
    _seen = {}
    for _k, _si, _bi, _a in plan:
        if _k == "split_row":
            continue                      # 分ける＝上で見た
        _fam = _k[:-3] if _k.endswith("_in") else _k
        # ★★本文は「種類」ではなく「物理の場所」でまとめる★★
        #   （2026-09-18・Codexの7回目／自分で再現した）
        #   ★消す操作を検査から外していたのが誤り★＝
        #   同じ行を `drop_line` で2件並べると、計画には2件入るのに
        #   実際の削除は集合に畳まれて1件＝
        #   ★「2件やりました」と報告して1件しか効かない★（実測）。
        #   ★種類でまとめると交差が漏れる★＝`replace` と `drop_line` は
        #   別の種類なので、同じ行に並べても気づけない。
        #   ★同じ文が2か所にある場合は別の行なので妨げない★（`_bi` が違う）。
        _key = (("body", _si, _bi) if _fam in ("replace", "drop")
                else (_fam, _si, str(_bi)))
        _seen.setdefault(_key, []).append(_a)
    for _key, _as in _seen.items():
        if len(_as) > 1:
            result["problems"].append(
                f"同じ場所を{len(_as)}回は直せません"
                f"（{_as[0].get('where') or _key[0]}）"
                "／★どれも『変更前の記事』から組まれるので、"
                "後のものだけが効いたり、書く時だけ失敗したりします。"
                "1件ずつ決め直してください★")
            return result
    _wc = whole_conflicts(plan)
    if _wc:
        result["problems"].append(_wc)
        return result
    if _splits:
        for _k, _si, _bi, _a in plan:
            if _k not in ("table_cell", "table_cell_in"):
                continue
            _ti, _ri, _ci = _bi
            # ★一律で断る★（2026-09-18・Codexの7回目で食い違いを指摘された）
            #   ★直す前は「分ける行 ≦ 直すセルの行」だけ★だったので、
            #   手順書・コミットに書いた「一律拒否」と実装が違っていた。
            #   ★安全上の穴ではない★（前のセルはずれない）が、
            #   ★書いてあることと違う★のがいちばん危ない（次に読む人が誤解する）。
            _at = _splits.get((_si, _ti), [])
            if _at:
                result["problems"].append(
                    "同じ表で「行を分ける」と「セルを直す」を一緒にはできません"
                    f"（分ける行 {sorted(_at)} / 直すセル {_a.get('where')}）"
                    "／★行がずれて別のセルへ書くので、分けてから決め直してください★")
                return result

    for kind, si, bi, a in plan:
        result["done"].append({"op": a["op"], "why": a["why"][:60]})

    # ★★見るだけのときも「書く直前」まで通す★★（2026-08-29・台帳#500）
    #   ★今回の不具合は、書き込みの1行目でだけ落ちた★ので、
    #   空打ちでは「10件すべて通ります」と出ていた。
    #   ＝置き場所の組み立てまでは、見るだけのときもやっておく。
    #   （実際にファイルへ書くのは apply_it のときだけ）
    tmp = p + ".tmp"

    # ★★書く直前に、担当と合意の関門を必ず通す★★（2026-09-11・台帳#514/#640）
    #   ★ここが抜けていた★＝関門は task_guard にちゃんと在ったのに、
    #   書く側が一度も呼んでいなかった。3回踏んだ（8/30に2回・9/11に1回）。
    #   ★見るだけのとき（apply_it=False）は通さない★＝
    #   担当を取る前に下読みできるほうが実務に合う。書くときだけ止める。
    if apply_it and guard:
        _gw = _guard_problem(slug)
        if _gw:
            result["problems"].append(_gw)
            return result

    if apply_it:
      # ★★書き込みの途中で断ったら、1文字も書かずに理由を返す★★
      #   （2026-09-18）＝例外のまま外へ投げると、
      #   呼ぶ側（無人タスク）が理由を受け取れず落ちるだけになる。
      #   ★書き込みは最後にまとめて行う★ので、途中で止めても記事は無傷。
      _before_write = json.loads(json.dumps(d))     # ★根拠3欄の土台が変わったかを比べるため★
      try:
        for kind, si, bi, a in plan:
            if kind in WHOLE_KINDS:
                continue                  # ★最後にまとめて消す★（_apply_whole）
            if kind in OUTSIDE_KINDS:
                # ★節の外は sections を触らない★（場所の指し方が違う）
                _write_outside(d, kind, si, bi, a["after"],
                           a.get("before") or "")
                continue
            sec = d["sections"][si]
            if kind == "split_row":
                # ★分けた行に差し替える★（bi は表の番号・_ri は行の番号）
                _rows = sec["tables"][bi]["rows"]
                _made, _w4 = split_row_plan(_rows[a["_ri"]], a["after"],
                                            str(a.get("sep") or ""))
                if _w4:
                    raise _StopWrite(_w4)
                _rows[a["_ri"]:a["_ri"] + 1] = _made
                continue
            if kind == "replace":
                sec["body"][bi] = a["after"]
            elif kind == "replace_in":
                # ★段落の一部だけを直す★（2026-08-30・台帳#512）
                _ln = sec["body"][bi]
                sec["body"][bi] = _ln.replace(a["before"], a["after"], 1)
            elif kind in ("table_cell", "table_cell_in"):
                # ★表のセル★（2026-09-18・台帳#698）
                _ti2, _ri2, _ci2 = bi
                # ★★書く直前に、そのセルをもう一度照合する★★
                #   （2026-09-18・Codexの指摘）
                #   ★なぜ要るか★＝場所（行番号）は**変更前の記事**から組むのに、
                #   書き込みは順番に当てる。同じ表で `split_row` が先に走ると
                #   行が増えて**後ろの行がずれる**ので、
                #   ★狙ったセルの1つ手前（別のセル）へ書いてしまう★。
                #   ★組んだときの中身と違えば、1文字も書かずに止める★
                try:
                    _cur2 = sec["tables"][_ti2]["rows"][_ri2][_ci2]
                except Exception:                            # noqa: BLE001
                    _cur2 = None
                _cur2 = _cell_str(_cur2)
                _okc = isinstance(_cur2, str) and (
                    _cur2 == a["before"] if kind == "table_cell"
                    else _cur2.count(a["before"]) == 1)
                if not _okc:
                    raise _StopWrite(
                        "書く直前にセルの中身が変わっています"
                        f"（{a.get('where') or ''}）"
                        "／★行がずれた可能性があるので"
                        "1文字も書きません★")
                _set_cell(sec["tables"][_ti2]["rows"][_ri2], _ci2,
                          _cur2.replace(a["before"], a["after"], 1)
                          if kind == "table_cell_in" else a["after"], a.get("badge"))
            elif kind == "table_note":
                sec["tables"][bi]["note"] = a["after"]
            elif kind == "table_note_in":
                _nt = sec["tables"][bi]["note"]
                sec["tables"][bi]["note"] = _nt.replace(
                    a["before"], a["after"], 1)
            elif kind == "table_label":
                sec["tables"][bi]["label"] = a["after"]
            elif kind == "table_label_in":
                sec["tables"][bi]["label"] = sec["tables"][bi]["label"].replace(
                    a["before"], a["after"], 1)
            elif kind != "drop":
                # ★★知らない種類は黙って飛ばさない★★（2026-09-18・自分で踏んだ）
                #   ★直す前★＝組んだ種類をここが知らないと、**何もせずに次へ進み**、
                #   それでも「★書きました★ 2 件」と報告していた。
                #   実際、表のセルを直す種類を足した日に、
                #   ★1件しか書いていないのに2件書いたと言った★。
                raise _StopWrite(
                    f"知らない書き換えの種類です: {kind!r}"
                    "／★組んだのに書けていません（黙って飛ばしません）★")
        for si, idxs in dropping.items():
            body = d["sections"][si]["body"]
            d["sections"][si]["body"] = [x for i, x in enumerate(body)
                                         if i not in idxs]
        _apply_whole(d, plan)
        # ★★新台で土台の欄（天井・狙い目・朝一・モード）を直したら、2AIが書いた根拠3欄を未確認へ戻す★★
        #   （2026-11-10・Codexの3回目の洗い出し＝育成と mode_apply には在ったが、記事を直すこの道に無かった）
        import derived_sections as _dsx
        _rev = _dsx.revert_if_basis_changed(_before_write, d, _dsx._row(slug))
        if _rev:
            result["reverted_written"] = _rev
      except _StopWrite as _we:
        # ★ここまでの書き換えは写しの上だけ★＝本物のファイルは無傷
        #   ★捕まえるのは「意図して止めた」ときだけ★（2026-09-18・Codexの指摘）
        #   ★直す前はファイルを置き換えたあとまで try の中★だったので、
        #   置き換え後に落ちると「記事は変わったのに wrote=False」と
        #   誤って報告し得る形だった。
        result["problems"].append(str(_we))
        result["done"] = []
        result["wrote"] = False
        return result
      # ★★ここから先は try の外★★＝ファイルへ書くところで落ちたら、
      #   握りつぶさずそのまま外へ出す（黙って「書いていない」と言わない）。
      with io.open(tmp, "w", encoding="utf-8", newline="\n") as f:
          json.dump(d, f, ensure_ascii=False, indent=1)
          f.write("\n")
      os.replace(tmp, p)
      # ★消した段落は控えに残す★（2026-08-30・あとから戻せるように）
      #   ★書けたときだけ残す★（書かずに終わった回の記録を作らない）
      if result.get("removed_lines"):
          result["removed_log"] = _record_removed(
              slug, [x["text"] for x in result["removed_lines"]], dec)
      result["wrote"] = True
    return result


def _selftest() -> int:
    """★試験の間だけ、消した段落の控えを一時の置き場へ向け直す（必ず戻す）★"""
    import tempfile as _tf_rm
    import shutil as _sh_rm
    global _REMOVED_OVERRIDE
    _keep_rm = _REMOVED_OVERRIDE
    _tmp_rm = _tf_rm.mkdtemp(prefix="dn_removed_")
    _REMOVED_OVERRIDE = os.path.join(_tmp_rm, "removed_lines.jsonl")
    try:
        code = _selftest_body()
        _p_rm = _record_removed("zzz_probe", ["試験の行"], {})
        _ok = (_p_rm == os.path.join(_tmp_rm, "removed_lines.jsonl"))
        print(("✅" if _ok else "❌") + " ★試験の間は、消した段落の控えを本番に書かない（一時の置き場へ）★")
        return code if _ok else 1
    finally:
        _REMOVED_OVERRIDE = _keep_rm
        _sh_rm.rmtree(_tmp_rm, ignore_errors=True)


def _selftest_body() -> int:
    import tempfile
    ng = []

    ran = [0]

    def t(name, cond):
        # ★試した数を数える★（2026-08-27）
        #   ★直す前は分母が手書きの「22」だった★ので、
        #   試験を足しても分母が増えず、★足した分が数えられなかった★
        #   （監査51が見張っている型そのもの）。
        ran[0] += 1
        print(("✅ " if cond else "❌ ") + name)
        if not cond:
            ng.append(name)

    # ★★チェッカーの線を2AIへ渡す★★（2026-10-02）＝直す前は名前と最大値だけだった
    _ck1 = {"modes": [{"key": "cz", "label": "CZ間"}],
            "modeData": {"cz": {"good": 250, "caution": 180, "note": "CZ天井600G",
                                "byRate": {"eq56": {"good": 300}}}}}
    _ck2 = {"modes": [{"key": "normal", "label": "通常時"}],
            "normal": {"good": 500, "ceiling": 999, "limit": 750, "target": 570,
                       "cycle": [1, 2]}}
    _l1, _l2 = checker_lines(_ck1), checker_lines(_ck2)
    t("★★チェッカーの線（狙い目・手前・注記・交換率ごと）を2AIへ渡す★★"
      "（直す前は名前と最大値だけで、記事との食い違いに気づけなかった）",
      _l1 and _l1[0].get("good") == 250 and _l1[0].get("caution") == 180
      and _l1[0].get("byRate") == {"eq56": {"good": 300}}
      and "CZ天井" in str(_l1[0].get("note")))
    t("　線が checker の直下にある機種でも渡す",
      _l2 and _l2[0].get("good") == 500 and _l2[0].get("ceiling") == 999)
    t("　読者に見えている天井（limit）・目安（target）・周期（cycle）も渡す"
      "（2AIの代役レビューで2人とも指摘）",
      _l2 and _l2[0].get("limit") == 750 and _l2[0].get("target") == 570
      and _l2[0].get("cycle") == [1, 2])

    td = tempfile.mkdtemp()
    _keep = globals()["DETAILS"]
    globals()["DETAILS"] = td

    def _sha_of(slug):
        """★その記事のいまの指紋★（決定ファイルに必ず要る）。

        ★記事が無いときは合わない値を返す★＝
        その試験は「指紋が違う」か「機種が無い」で断られるのが正しい。
        """
        import hashlib as _h
        _p = os.path.join(td, str(slug) + ".json")
        if not os.path.isfile(_p):
            return "0" * 64
        _t = io.open(_p, encoding="utf-8").read().encode("utf-8")
        return _h.sha256(_t.replace(bytes([13, 10]), bytes([10]))).hexdigest()
    try:
        D = {"slug": "x", "sections": [
            {"title": "ヤメ時の判断",
             "body": ["A の行です。", "B の行です。", "C の行です。"]}]}
        p = os.path.join(td, "x.json")
        with io.open(p, "w", encoding="utf-8", newline="\n") as f:
            json.dump(D, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec(actions, by=("Claude", "codex"), sha=None):
            q = os.path.join(td, "d.json")
            io.open(q, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "x",
                 "source_sha256": _sha_of("x"),
                 "decided_by": list(by), "actions": actions,
                 **({"source_sha256": sha} if sha else {})},
                ensure_ascii=False))
            return q

        # ★★潰れた行を分ける★★（2026-09-01・Codexの助言）
        #   ★文字を1つも増やさない★＝元のセル == 分けたセルをつないだもの
        _R = ["ケロット柄 虹", {"text": "設定5以上 設定6", "badge": "ok"}]
        _made, _w = split_row_plan(_R, [["ケロット柄", "設定5以上"],
                                        ["虹", "設定6"]], " ")
        t("★★潰れた行を分けられる★★（バッジは元のまま両方へ引き継ぐ）",
          not _w and _made == [
              ["ケロット柄", {"text": "設定5以上", "badge": "ok"}],
              ["虹", {"text": "設定6", "badge": "ok"}]])
        t("★★文字が1つでも変われば断る★★（分けるだけ、が守れていない）",
          split_row_plan(_R, [["ケロット柄", "設定5以上"],
                              ["虹", "設定6以上"]], " ")[1] != "")
        # ★理由の文まで見る★（隣の守りが断っているだけでは、その守りを
        #   消しても試験が赤くならない＝一度も試していないのと同じ）
        t("　列の数が変われば断る",
          "列にしてください" in split_row_plan(
              _R, [["ケロット柄"], ["虹"]], " ")[1])
        t("　分けたあとの行が並びでなければ断る",
          "列にしてください" in split_row_plan(_R, ["あ", "い"], " ")[1])
        t("　空のセルは作らせない",
          split_row_plan(["あ い", "x y"], [["あ", "x"], ["い", ""]], " ")[1]
          != "")
        t("　区切りが空なら断る", split_row_plan(_R, [["a", "b"]], "")[1] != "")
        t("　分けたあとが1行なら断る",
          split_row_plan(_R, [["ケロット柄 虹", "設定5以上 設定6"]], " ")[1]
          != "")
        t("　行の場所は決まった形でしか受け取らない",
          row_target("sections[6].tables[0].rows[5]") == (6, 0, 5)
          and row_target("sections[6].tables[0]") is None
          and row_target("../../x") is None)

        # ★★文を丸ごと落とす★★（2026-09-01・Codexの助言）
        #   ★これが要る理由★＝一文を消す言い換えは、
        #   **後ろに残る数値の係り先が動く**ので `_shape()` が断る（正しい守り）。
        #   ★`_shape()` を緩めるのではなく、専用の操作を足した★
        _L = "あああです。天井は999Gで、600Gに短縮されます。機械割は97.8%です。"
        _out, _why = drop_sentence_from(_L, "天井は999Gで、600Gに短縮されます。")
        t("★★文を落とすと、それ以外は1文字も変わらない★★",
          not _why and _out == "あああです。機械割は97.8%です。")
        t("　完全な一文でなければ落とさない（文の途中では切らない）",
          drop_sentence_from(_L, "600Gに短縮されます")[1] != "")
        t("　落とすとその要素が空になるなら断る",
          drop_sentence_from("これだけです。", "これだけです。")[1] != "")
        t("　同じ文が2つあるなら、どちらか決められないので断る",
          drop_sentence_from("あ。あ。い。", "あ。")[1] != "")
        t("　どこにも無い文なら断る",
          drop_sentence_from(_L, "存在しない文です。")[1] != "")

        r = apply_decision(dec([{"op": "drop", "text": "B の行です。",
                                 "why": "言い換え", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]))
        t("★決めたとおりに消せる★", not r["problems"] and len(r["done"]) == 1)

        r2 = apply_decision(dec([{"op": "drop", "text": "B の行です",
                                  "why": "1文字違い"}]))
        t("★★逐語が1文字でも違えば何もしない★★", bool(r2["problems"]))

        r3 = apply_decision(dec([{"op": "replace",
                                  "before": "A の行です。",
                                  "after": "A の行は 999G です。",
                                  "why": "数値を足す", "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}]))
        t("★★数値が変わる言い換えは受け取らない★★（新値発明禁止）",
          bool(r3["problems"]))

        r4 = apply_decision(dec([{"op": "drop", "text": "A の行です。",
                                  "why": "…", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"},
                                 {"op": "drop", "text": "B の行です。",
                                  "why": "…", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"},
                                 {"op": "drop", "text": "C の行です。",
                                  "why": "…", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]))
        t("★★セクションが空になる決定は受け取らない★★", bool(r4["problems"]))

        try:
            _load_decision(dec([{"op": "drop", "text": "A の行です。",
                                 "why": "…", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}], by=("Claude",)))
            t("★★判断者が1人の決定は受け取らない★★", False)
        except ValueError as e:
            t("★★判断者が1人の決定は受け取らない★★", "2つ以上" in str(e))

        try:
            _load_decision(dec([{"op": "drop", "text": "A の行です。", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]))
            t("　理由の無い操作は受け取らない", False)
        except ValueError:
            t("　理由の無い操作は受け取らない", True)

        try:
            _load_decision(dec([{"op": "rewrite", "text": "x", "why": "y"}]))
            t("　知らない操作は受け取らない", False)
        except ValueError:
            t("　知らない操作は受け取らない", True)

        r5 = apply_decision(dec([{"op": "drop", "text": "B の行です。",
                                  "why": "…", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}], sha="0" * 64))
        t("★★判断したときから記事が変わっていたら何もしない★★",
          bool(r5["problems"]))

        # ★1件でも外れたら、通る分も書かない★
        r6 = apply_decision(dec([{"op": "drop", "text": "B の行です。",
                                  "why": "…", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"},
                                 {"op": "drop", "text": "無い行", "why": "…", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]),
                            apply_it=True, guard=False)
        t("★★1件でも外れたら何も書かない★★", bool(r6["problems"]))
        with io.open(p, encoding="utf-8") as f:
            t("　記事はそのまま",
              len(json.load(f)["sections"][0]["body"]) == 3)

        # ★★消すことで「どちらが正解か」を選んでしまう場合★★
        #   （2026-08-21・Codexの設計レビュー。対照実験つき）
        E = {"slug": "y", "sections": [
            {"title": "天井・恩恵",
             "body": ["通常時の天井は 500G です。",
                      "通常時の天井は 600G です。",
                      "恩恵は AT 直撃です。"]}]}
        q = os.path.join(td, "y.json")
        with io.open(q, "w", encoding="utf-8", newline="\n") as f:
            json.dump(E, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_y(actions):
            r = os.path.join(td, "dy.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "y",
                 "source_sha256": _sha_of("y"),
                 "decided_by": ["Claude", "codex"], "actions": actions},
                ensure_ascii=False))
            return r

        r8 = apply_decision(dec_y([{"op": "drop",
                                    "text": "通常時の天井は 500G です。",
                                    "why": "600Gのほうが正しそう", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]))
        t("★★消すと数値が記事から無くなる決定は受け取らない★★"
          "（どちらが正解かを選ぶことになる）",
          bool(r8["problems"]) and "500" in "".join(r8["problems"]))

        # 同じ数値が他にも残っている＝重複を1つにするだけ → 通る
        F = {"slug": "z", "sections": [
            {"title": "天井・恩恵",
             "body": ["通常時の天井は 500G です。",
                      "通常時の天井は 500G です。",
                      "恩恵は AT 直撃です。"]}]}
        with io.open(os.path.join(td, "z.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(F, f, ensure_ascii=False, indent=1)
            f.write("\n")
        rz = os.path.join(td, "dz.json")
        io.open(rz, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "z",
             "source_sha256": _sha_of("z"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "drop",
                          "text": "通常時の天井は 500G です。",
                          "why": "同じ行が2つある", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]},
            ensure_ascii=False))
        r9 = apply_decision(rz)
        t("　同じ数値が他の行にも残る削除（重複）は通る", not r9["problems"])

        # ★★数値は token で比べる★★（2026-08-22・実データで素通りして分かった）
        #   ★直す前は「文字が含まれるか」で見ていた★ので、
        #   「最大7pt」を消しても「97.7%」の中の 7 に当たって通ってしまった。
        G = {"slug": "g", "sections": [
            {"title": "天井・恩恵",
             "body": ["ポイントは最大7ptです。",
                      "機械割は97.7%です。",
                      "天井は1000Gです。"]}]}
        with io.open(os.path.join(td, "g.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(G, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_g(actions):
            r = os.path.join(td, "dg.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "g",
                 "source_sha256": _sha_of("g"),
                 "decided_by": ["Claude", "codex"], "actions": actions},
                ensure_ascii=False))
            return r

        rg = apply_decision(dec_g([{"op": "drop",
                                    "text": "ポイントは最大7ptです。",
                                    "why": "わざと"}]))
        t("★★同じ文が他に残らない削除は、2AIの判断を求める★★"
          "／★裸の数字で見ていたころは、97.7%の中の7に当たって素通りした★",
          bool(rg["problems"])
          and "まったく同じ文が他にありません" in "".join(rg["problems"]))

        # ★★全部やったあとで数値が消えるのを見る★★
        #   1件ずつ見るだけだと、重複した2行を「両方」消す決定が通ってしまう。
        H = {"slug": "h", "sections": [
            {"title": "天井・恩恵",
             "body": ["リセットは700Gに短縮されます。",
                      "リセット時は700Gに短縮されます。",
                      "通常時の天井は1000Gです。"]}]}
        with io.open(os.path.join(td, "h.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(H, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_h(actions):
            r = os.path.join(td, "dh.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "h",
                 "source_sha256": _sha_of("h"),
                 "decided_by": ["Claude", "codex"], "actions": actions},
                ensure_ascii=False))
            return r

        # ★言い回しが少し違う重複は、2AIが「同じ内容だ」と言う★
        #   （機械は「同じ言葉に付いた同じ数値が残るか」までしか分からない）
        rh1 = apply_decision(dec_h([{"op": "drop",
                                     "text": "リセットは700Gに短縮されます。",
                                     "why": "重複の片方",
                                     "meaning_why": "次の行とまったく同じ内容で、言い方だけが違います"}]))
        t("　重複の片方だけを消すのは通る", not rh1["problems"])

        # ★2AIの判断つきにして、最後の数え直しだけが効く形にする★
        #   （2026-08-27）★そうしないと1件ずつの検査が先に断って、
        #   狙った守りを一度も試せない★（罠④）。
        rh2 = apply_decision(dec_h([
            {"op": "drop", "text": "リセットは700Gに短縮されます。",
             "why": "重複の片方",
             "meaning_why": "次の行と同じ内容で、言い方だけが違います"},
            {"op": "drop", "text": "リセット時は700Gに短縮されます。",
             "why": "もう片方も",
             "meaning_why": "前の行と同じ内容で、言い方だけが違います"}]))
        t("★★両方消して数値が記事から無くなる決定は受け取らない★★"
          "（1件ずつ見るだけでは両方とも通っていた）",
          bool(rh2["problems"]) and "700" in "".join(rh2["problems"]))

        # ★★数値が変わる言い換えは、出どころを言えたときだけ通す★★
        #   （2026-08-22・運営者の指摘「台帳に回すな　その場で解決しろ」）
        #   ★これが無いと、サイト自身が既に公開している値でさえ書けず、
        #     決められないものが台帳（人の待ち行列）へ落ちた★
        K = {"slug": "k", "sections": [
            {"title": "当サイトの狙い目",
             "body": ["天井1000Gに対して6.4割のラインです。",
                      "スルーが多い台はさらに期待できます。"]}]}
        with io.open(os.path.join(td, "k.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(K, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_k(act, removed=None):
            r = os.path.join(td, "dk.json")
            body = {"schema_version": SCHEMA, "slug": "k",
                    "source_sha256": _sha_of("k"),
                    "decided_by": ["Claude", "codex"], "actions": [act]}
            if removed:
                body["numbers_removed"] = removed
            io.open(r, "w", encoding="utf-8").write(
                json.dumps(body, ensure_ascii=False))
            return r

        base_act = {"op": "replace",
                    "before": "天井1000Gに対して6.4割のラインです。",
                    # ★出どころと同じ言い方で書く★（2026-08-27）
                    "after": "等価狙い目は640G〜です。",
                    "why": "…", "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}

        rk1 = apply_decision(dec_k(dict(base_act)))
        t("★★出どころを言わない数値の変更は受け取らない★★",
          bool(rk1["problems"]) and "出どころ" in "".join(rk1["problems"]))

        rk2 = apply_decision(dec_k(
            dict(base_act, numbers_from="サイトのどこにも無い逐語")))
        t("★★出どころの逐語がサイトに無ければ受け取らない★★",
          bool(rk2["problems"]) and "見つかりません" in "".join(rk2["problems"]))

        # ★出どころは、この機種の公開データに実在する逐語でなければならない★
        #   ここでは記事の中の別の行を出どころにする
        K2 = {"slug": "k2", "sections": [
            {"title": "当サイトの狙い目",
             "body": ["天井1000Gに対して6.4割のラインです。",
                      "スルーが多い台はさらに期待できます。"]},
            {"title": "狙い目の根拠",
             "body": ["等価狙い目は640G〜です。", "根拠はこうです。"]}]}
        with io.open(os.path.join(td, "k2.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(K2, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_k2(act, removed=None):
            r = os.path.join(td, "dk2.json")
            body = {"schema_version": SCHEMA, "slug": "k2",
                    "source_sha256": _sha_of("k2"),
                    "decided_by": ["Claude", "codex"], "actions": [act]}
            if removed:
                body["numbers_removed"] = removed
            io.open(r, "w", encoding="utf-8").write(
                json.dumps(body, ensure_ascii=False))
            return r

        rk3 = apply_decision(dec_k2(
            dict(base_act, after="等価狙い目は555G〜です。",
                 numbers_from="等価狙い目は640G〜です。"),
            removed=[{"n": "6.4", "why": "派生値"},
                     {"n": "1000", "why": "他にある"}]))
        t("★★出どころに無い数値は足せない★★（でっち上げを止める）",
          bool(rk3["problems"]) and "555" in "".join(rk3["problems"]))

        rk4 = apply_decision(dec_k2(
            dict(base_act, numbers_from="等価狙い目は640G〜です。")))
        t("★★消える数値を名指ししていなければ受け取らない★★",
          bool(rk4["problems"]) and "6.4" in "".join(rk4["problems"]))

        rk5 = apply_decision(dec_k2(
            dict(base_act, numbers_from="等価狙い目は640G〜です。",
                 meaning_why="サイト自身が公開している狙い目に言い換えただけです"),
            removed=[{"n": "6.4", "why": "640÷1000の派生表現で独立した情報がない"},
                     {"n": "1000", "why": "わざと：ここでは消えないが名指ししても害はない"}]))
        t("　出どころが実在し、消える数値を理由つきで名指しすれば通る",
          not rk5["problems"])

        # ★★出どころは「2AIが独立2出典で確定させた記録」でもよい★★（2026-10-29）＝記事にまだ無い
        #   正しい値を足せる。★記録が無い・別の項目・数字が記録に無い、は断る★
        _keep_cs = globals()["confirmed_source"]
        try:
            globals()["confirmed_source"] = lambda s, f: (
                json.dumps({"1": "97.4%", "2": "98.9%", "6": "110.4%"}) if (s, f) == ("k2", "payout_rate")
                else None)
            _cact = dict(base_act, after="設定2の機械割は98.9%です。",
                         numbers_from_confirmed="payout_rate",
                         meaning_why="確定値の記録どおりに設定2の値を足す（試験）")
            _rm = [{"n": "6.4", "why": "派生値"}, {"n": "1000", "why": "他にある"}]
            t("★★確定値の記録を出どころにすれば、記事にまだ無い正しい値を足せる★★（数字は記録の中にある）",
              not apply_decision(dec_k2(_cact, removed=_rm))["problems"])
            t("　記録に無い数字は足せない（数字を作らない）",
              any("出どころに無い数値" in x for x in apply_decision(dec_k2(
                  dict(_cact, after="設定2の機械割は99.9%です。"), removed=_rm))["problems"]))
            t("　記録の無い項目名なら断る",
              any("確定値の記録" in x for x in apply_decision(dec_k2(
                  dict(_cact, numbers_from_confirmed="bonus_prob"), removed=_rm))["problems"]))
        finally:
            globals()["confirmed_source"] = _keep_cs
        import confirmed_values as _cvt
        _keep_fsc = _cvt.for_slug_checked
        try:
            _cvt.for_slug_checked = lambda s: {"payout_rate": {"value": {
                "1": "97.4%", "2": "98.9%", "_memo": {"99.9%": "未照合"}, "note": {"88.8%": "注記"}}}}
            _srcm = confirmed_source("k2", "payout_rate")
            t("★★出どころは出典と照合した値だけから作る★★（メモ・注記の数字は入れない・Codex review confirmed の1）",
              "98.9%" in _srcm and "2" in _srcm and "99.9" not in _srcm and "88.8" not in _srcm)
            t("　機種名の形が違えば、記録があっても読まない",
              confirmed_source("../x", "payout_rate") is None)
        finally:
            _cvt.for_slug_checked = _keep_fsc
        t("★確定値の記録を読むのはこの機種・完全一致の項目名だけ★（slug の形が違えば読まない）",
          confirmed_source("../x", "payout_rate") is None and confirmed_source("k2", "") is None)

        # ★★出どころは「ポチポチくんの控え（独立2出典で確かめた設定別の確率）」でもよい★★（2026-11-07）＝
        #   toaru_index2 の記事が「CZ確率の設定4〜6は未確認」と書いたまま、カウンターは2社一致の値を使っていた。
        #   ★控えのその機種・その rateKey だけ★。数字は控えの中にあること
        _keep_ps = globals().get("pochipochi_source")
        try:
            globals()["pochipochi_source"] = lambda s, k: (
                "4 / 1/222.3 / 5 / 1/215.8" if (s, k) == ("k2", "czHit") else None)
            _pact = dict(base_act, after="設定4は1/222.3、設定5は1/215.8です。",
                         numbers_from_pochipochi="czHit",
                         meaning_why="ポチポチくんの控えどおりに設定4と5の値を足す（試験）")
            _rm = [{"n": "6.4", "why": "派生値"}, {"n": "1000", "why": "他にある"}]
            t("★★ポチポチくんの控えを出どころにすれば、記事にまだ無い設定別の確率を足せる★★",
              not apply_decision(dec_k2(_pact, removed=_rm))["problems"])
            t("　控えに無い数字は足せない（数字を作らない）",
              any("出どころに無い数値" in x for x in apply_decision(dec_k2(
                  dict(_pact, after="設定4は1/199.9、設定5は1/215.8です。"), removed=_rm))["problems"]))
            t("　控えの無い rateKey なら断る",
              any("ポチポチくんの控え" in x for x in apply_decision(dec_k2(
                  dict(_pact, numbers_from_pochipochi="bell"), removed=_rm))["problems"]))
        finally:
            if _keep_ps is not None:
                globals()["pochipochi_source"] = _keep_ps
            else:
                globals().pop("pochipochi_source", None)
        _pp = os.path.join(td, "pochi_t.json")
        with io.open(_pp, "w", encoding="utf-8") as _f:
            json.dump({"schema_version": 1, "no_diff": {}, "configs": {"k2": {
                "settings": [1, 4], "fields": [{"id": "czHit", "label": "CZ", "sub": "初当り", "rateKey": "czHit"}], "rates": {"czHit": {"1": "1/235.6", "4": "1/222.3"}},
                "note": "設定9 1/111.1"}}}, _f, ensure_ascii=False)
        _sps = pochipochi_source("k2", "czHit", _pp)
        t("★★控えから作る出どころは、その rateKey の設定と値だけ★★（注記の数字は入れない）",
          bool(_sps) and "1/222.3" in _sps and "4" in _sps and "111.1" not in _sps)
        t("　別の機種・無い rateKey・形の違う機種名は読まない",
          pochipochi_source("k3", "czHit", _pp) is None and pochipochi_source("k2", "bb", _pp) is None
          and pochipochi_source("../k2", "czHit", _pp) is None)

        # ── 2026-08-27・台帳#487 節の外（表・要約・リード文）────────
        #   ★実例（真打 吉宗）★＝基本情報表が「スルーカウントリセット」、
        #   本文が「周期カウントがリセット」。この機種にスルー天井は無い。
        #   ★直す前は道具に口が無く、何回やり直しても直らなかった★
        M = {"slug": "m",
             "lead": "この機種は2026年4月6日導入。解析は順次更新予定。",
             "factTable": [["朝一リセット", "スルーカウントリセット"],
                           ["CZ間天井", "1000G+α（6周期）"],
                           ["機械割（設定6）", "114.0%"]],
             "summaryBoxes": [{"label": "狙い目", "value": "等価400G〜"}],
             "sections": [
                 {"title": "天井・恩恵",
                  "body": ["朝一は周期カウントがリセットされます。",
                           "CZ間天井は1000G+α（6周期）です。"]},
                 {"title": "当サイトの狙い目",
                  "body": ["等価400G〜が狙い目です。"]}]}
        with io.open(os.path.join(td, "m.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(M, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_m(actions, removed=None):
            r = os.path.join(td, "dm.json")
            body = {"schema_version": SCHEMA, "slug": "m",
                    "source_sha256": _sha_of("m"),
                    "decided_by": ["Claude", "codex"], "actions": actions}
            if removed:
                body["numbers_removed"] = removed
            io.open(r, "w", encoding="utf-8").write(
                json.dumps(body, ensure_ascii=False))
            return r

        rm1 = apply_decision(dec_m([
            {"op": "replace", "before": "スルーカウントリセット",
             "after": "周期カウントリセット",
             "why": "この機種にスルー天井は無い（本文と揃える）", "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}]),
            apply_it=True, guard=False)
        with io.open(os.path.join(td, "m.json"), encoding="utf-8") as f:
            _m1 = json.load(f)
        t("★★★基本情報表の食い違いを直せる★★★"
          "／★これが無くて台帳#276が永久に閉じられなかった★",
          not rm1["problems"] and _m1["factTable"][0][1] == "周期カウントリセット")
        t("　直したい欄だけが変わる（隣の行は元のまま）",
          _m1["factTable"][1][1] == "1000G+α（6周期）"
          and _m1["factTable"][0][0] == "朝一リセット")

        rm2 = apply_decision(dec_m([
            {"op": "replace", "before": "等価400G〜",
             "after": "等価400G〜（CZ間）",
             "why": "本文と同じ言い方にそろえる", "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}]), apply_it=True, guard=False)
        with io.open(os.path.join(td, "m.json"), encoding="utf-8") as f:
            _m2 = json.load(f)
        t("★要約ボックスも直せる★",
          not rm2["problems"]
          and _m2["summaryBoxes"][0]["value"] == "等価400G〜（CZ間）")

        # ★★この試験は「事実を作る」形だった★★（2026-08-27・Codexの指摘1）
        #   ★直す前は、元の文に無い「スマスロAT機」を足して合格していた★
        #   ＝★試験そのものが、塞ぐべき穴を実演していた★。
        #   いまは「時間で嘘になる一文を落とす」だけにしてある。
        rm3 = apply_decision(dec_m([
            {"op": "replace",
             "before": "この機種は2026年4月6日導入。解析は順次更新予定。",
             "after": "この機種は2026年4月6日導入。",
             "why": "時間で嘘になる文（順次更新予定）を落とす", "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}]),
            apply_it=True, guard=False)
        with io.open(os.path.join(td, "m.json"), encoding="utf-8") as f:
            _m3 = json.load(f)
        t("★リード文も直せる★（時間で嘘になる文を落とせる）",
          not rm3["problems"] and "順次更新予定" not in _m3["lead"])
        t("★★リード文にも、記事に無い事実は書き足せない★★"
          "／★私が書いた試験そのものが、この穴を実演していた★",
          bool(apply_decision(dec_m([
              {"op": "replace", "before": "この機種は2026年4月6日導入。",
               "after": "この機種は2026年4月6日に登場したスマスロAT機です。",
               "why": "わざと：記事に無い事実"}]))["problems"]))

        # ★★節の外でも、全部やったあとの数え直しが効く★★
        #   ★★1件ずつの検査を通る形にしてある★★（2026-08-27・罠④）
        #   ★直す前は数値が丸ごと消える書き換えにしていた★ので、
        #   「出どころが要ります」の検査が**先に**断っており、
        #   数え直しは一度も動いていなかった（壊しても試験が緑だった）。
        #   ここでは出どころを言い、足す数値（400）はその逐語にある。
        #   ＝1件ずつの検査は通る。★消えるのは 114（表にしか無い）★。
        rm4 = apply_decision(dec_m([
            {"op": "replace", "before": "114.0%",
             "after": "等価400G〜", "why": "わざと：表にしか無い数値が消える",
             "numbers_from": "等価400G〜が狙い目です。",
             # ★2AIの判断は済んでいる形にする★＝
             #   ここで見たいのは「全部あてたあとの数え直し」なので、
             #   手前の検査で断られると、その守りを一度も試せない。
             "meaning_why": "この試験では、数え直しの守りだけを見ています"}]))
        t("★★節の外でも、数え直しが効く（表にしか無い数値が消える）★★"
          "／★数え直しに入れ忘れると素通りする★",
          bool(rm4["problems"]) and "114" in "".join(rm4["problems"]))

        rm5 = apply_decision(dec_m([
            {"op": "drop", "text": "朝一リセット", "why": "わざと：行ごと消す"}]))
        t("　表の行ごと消す決定は受け取らない（言い換えだけ）",
          bool(rm5["problems"]))

        rm6 = apply_decision(dec_m([
            {"op": "replace", "before": "どこにも無い文字列",
             "after": "x", "why": "わざと"}]))
        t("　節の外にも無ければ、いままでどおり断る", bool(rm6["problems"]))

        # ★★2AIに見せていないものは直せない★★（2026-08-27・台帳#487）
        #   ★口を足しただけでは足りない★＝渡していなければ、
        #   2AIはそこに食い違いがあることに気づけない。
        _gm = gather("m")["article"]
        t("★2AIに表・要約・リード文を見せる（見せないものは直せない）★",
          bool(_gm.get("factTable")) and bool(_gm.get("summaryBoxes"))
          and bool(_gm.get("lead")))
        # ★★節の中の表のセルと、設定示唆の札も見せる★★（2026-11-10＝直す前は注記だけで、
        #   基本スペックの表や設定示唆の表の数字は毎朝の点検で一度も読まれていなかった）
        with io.open(os.path.join(td, "mt.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"slug": "mt", "sections": [
                {"title": "基本スペック", "type": "table",
                 "tables": [{"label": "L", "headers": ["項目", "内容"],
                             "rows": [["機械割", "97.7%〜114.9%"]], "note": "注"}]},
                {"title": "設定示唆まとめ", "type": "settei",
                 "rows": [["終了画面", {"text": "設定4以上", "badge": "strong"}]]}]},
                ensure_ascii=False))
        _gt = {s["title"]: s for s in gather("mt")["article"]["sections"]}
        t("★★2AIに節の中の表のセル（基本スペックの表など）を見せる★★",
          _gt["基本スペック"]["tables"][0]["rows"] == [["機械割", "97.7%〜114.9%"]]
          and _gt["基本スペック"]["tables"][0]["headers"] == ["項目", "内容"]
          and _gt["基本スペック"]["notes"] == ["注"])
        t("★★2AIに設定示唆の札（type=settei の rows）を見せる★★",
          _gt["設定示唆まとめ"]["rows"] == [["終了画面", {"text": "設定4以上", "badge": "strong"}]])

        # ── 2026-08-27・Codexのレビューで塞いだ穴 ────────────────
        N = {"slug": "n",
             "factTable": [["天井", "通常500G"]],
             "sections": [
                 {"title": "天井・恩恵",
                  "body": ["天井は500Gです。",
                           "AT中の獲得は500枚ほどです。",
                           "朝一は周期カウントがリセットされます。",
                           "通常500G"]}]}
        with io.open(os.path.join(td, "n.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(N, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_n(actions):
            r = os.path.join(td, "dn.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "n",
                 "source_sha256": _sha_of("n"),
                 "decided_by": ["Claude", "codex"], "actions": actions},
                ensure_ascii=False))
            return r

        # ①意味が反転する言い換え（数値は同じ）
        rn1 = apply_decision(dec_n([
            {"op": "replace", "before": "天井は500Gです。",
             "after": "天井は500G以下です。", "why": "わざと：意味が反転"}]))
        # ★この記事に「以下」は無いので、機械の検査が先に断る★
        #   （意味の判断まで行かない＝機械に分かることは機械が止める）
        # ★★ひらがなだけの反転も止める★★（2026-08-27・Codexの2回目）
        #   ★内容語だけ見ていたので、これは素通りしていた★
        rn1b = apply_decision(dec_n([
            {"op": "replace", "before": "天井は500Gです。",
             "after": "天井は500Gではありません。", "why": "わざと"}]))
        t("　ひらがなだけの打ち消しも、2AIの判断を求める",
          bool(rn1b["problems"])
          and "meaning_why" in "".join(rn1b["problems"]))
        rn1c = apply_decision(dec_n([
            {"op": "replace", "before": "天井は500Gです。",
             "after": "天井は500Gのスマスロです。", "why": "わざと：新しい語"}]))
        # ★★出どころは実在する逐語でなければならない★★（同・2回目）
        #   ★直す前は中身を見ていなかった★ので、架空の逐語で抜けられた。
        rn1d = apply_decision(dec_n([
            {"op": "replace", "before": "天井は500Gです。",
             "after": "天井は500Gのスマスロです。",
             "numbers_from": "サイトのどこにも無い逐語です",
             "why": "わざと"}]))
        # ★対照★＝助詞をまたぐ組み替えは通る（正しい言い換えを止めない）
        rn2 = apply_decision(dec_n([
            {"op": "replace", "before": "朝一は周期カウントがリセットされます。",
             "after": "朝一は周期カウントリセットです。",
             "why": "言い換え", "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}]))
        t("　（対照）助詞をまたぐ組み替えは通る", not rn2["problems"])

        # ②数値の並びを入れ替える
        rn3 = apply_decision(dec_n([
            {"op": "replace", "before": "天井は500Gです。",
             "after": "天井は500Gです。", "why": "同じ", "where": "body", "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}]))
        t("　同じ内容の書き換えは通る（並び検査の対照）", not rn3["problems"])

        O = {"slug": "o", "sections": [
            {"title": "天井・恩恵",
             "body": ["通常500G／リセット600Gです。", "ほかの行です。"]}]}
        with io.open(os.path.join(td, "o.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(O, f, ensure_ascii=False, indent=1)
            f.write("\n")
        ro = os.path.join(td, "do.json")
        io.open(ro, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "o",
             "source_sha256": _sha_of("o"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace",
                          "before": "通常500G／リセット600Gです。",
                          "after": "通常600G／リセット500Gです。",
                          "why": "わざと：役割の入れ替え"}]},
            ensure_ascii=False))
        rn4 = apply_decision(ro)

        # ③単位が違えば別の数値
        #   ★専用の記事で試す★＝他所に「500G」があると、
        #   消しても本当に残っているので穴の再現にならない（実際に踏んだ）。
        U = {"slug": "u", "sections": [
            {"title": "天井・恩恵",
             "body": ["天井は500Gです。",
                      "AT中の獲得は500枚ほどです。",
                      "ほかの行です。"]}]}
        with io.open(os.path.join(td, "u.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(U, f, ensure_ascii=False, indent=1)
            f.write("\n")
        ru = os.path.join(td, "du.json")
        io.open(ru, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "u",
             "source_sha256": _sha_of("u"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "drop", "text": "天井は500Gです。",
                          "why": "わざと：残るのは500枚だけ"}]},
            ensure_ascii=False))
        rn5 = apply_decision(ru)
        t("★★同じ文が他に残らない削除は、2AIの判断を求める★★"
          "／★直す前は「獲得500枚」があれば天井500Gを消せた★",
          bool(rn5["problems"])
          and "まったく同じ文が他にありません" in "".join(rn5["problems"]))

        # ④同じ文字が2か所にある
        rn6 = apply_decision(dec_n([
            {"op": "replace", "before": "通常500G",
             "after": "通常500G", "why": "場所を言わない"}]))
        t("★★同じ文字が2か所にあれば、どちらかを言わせる★★"
          "／★直す前は本文が先に当たり、表を直したい決定が本文を変えた★",
          bool(rn6["problems"]) and "か所" in "".join(rn6["problems"]))
        rn7 = apply_decision(dec_n([
            {"op": "replace", "before": "通常500G", "after": "通常500G",
             "where": "fact", "why": "表を直す", "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}]))
        t("　（対照）場所を言えば通る", not rn7["problems"])
        LB = {"slug": "lb", "sections": [
            {"title": "設定示唆まとめ", "type": "table", "tables": [
                {"label": "※現在解析待ちです。情報が公開され次第更新します。",
                 "headers": ["示唆", "内容"], "rows": [["終了画面", "設定2以上"]]}]}]}
        with io.open(os.path.join(td, "lb.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(LB, f, ensure_ascii=False, indent=1)
            f.write("\n")
        _rlb = os.path.join(td, "dlb.json")
        io.open(_rlb, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "lb", "source_sha256": _sha_of("lb"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace", "before": "※現在解析待ちです。情報が公開され次第更新します。",
                          "after": "確認できた設定示唆の一覧です。", "where": "table_label",
                          "why": "示唆が載ったので約束の文を外す",
                          "meaning_why": "2AIで読み比べ、表の中身は変わらず約束の文だけが古いと判断しました"}]},
            ensure_ascii=False))
        _glb = apply_decision(_rlb, apply_it=True, guard=False)
        _now_lb = json.loads(io.open(os.path.join(td, "lb.json"), encoding="utf-8").read())
        t("★★表の小見出し（table_label）を2AIの決定で直せる★★（代役の指摘＝「解析待ち」の小見出しが残った）",
          not _glb["problems"]
          and _now_lb["sections"][0]["tables"][0]["label"] == "確認できた設定示唆の一覧です。")

        # ★★設定示唆の札（節の直下の rows＝trigger/hint）も2AIの決定で直せる★★（2026-11-15・朝タスク）
        #   ★直す前は直す場所が無く★、38記事の札の誤り（REG中ボイスの示唆の取り違え・偶奇の逆）を直せなかった
        SR = {"slug": "sr", "sections": [
            {"title": "設定示唆まとめ", "type": "settei", "rows": [
                {"trigger": "REG中ボイス：Unbelievable〜Amazing", "hint": "高設定示唆"},
                {"trigger": "トロフィー：銅", "hint": "設定2以上濃厚"}]}]}
        with io.open(os.path.join(td, "sr.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(SR, f, ensure_ascii=False, indent=1)
            f.write("\n")
        _rsr = os.path.join(td, "dsr.json")
        io.open(_rsr, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "sr", "source_sha256": _sha_of("sr"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace", "before": "REG中ボイス：Unbelievable〜Amazing",
                          "after": "REG中ボイス：Amazing", "where": "settei",
                          "why": "Unbelievable は高設定示唆（強）でAmazingだけが設定5以上",
                          "meaning_why": "2AIで出典を読み、札の対象をAmazingだけに絞ると判断しました"},
                         {"op": "replace", "before": "高設定示唆", "after": "高設定示唆（強）", "where": "settei",
                          "why": "出典は高設定示唆の強",
                          "meaning_why": "2AIで出典を読み、示唆の強さが強だと判断しました"}]},
            ensure_ascii=False))
        _gsr = apply_decision(_rsr, apply_it=True, guard=False)
        _now_sr = json.loads(io.open(os.path.join(td, "sr.json"), encoding="utf-8").read())
        t("★★設定示唆の札（rows の trigger / hint）を2AIの決定で直せる★★（2026-11-15）",
          not _gsr["problems"]
          and _now_sr["sections"][0]["rows"][0] == {"trigger": "REG中ボイス：Amazing", "hint": "高設定示唆（強）"}
          and _now_sr["sections"][0]["rows"][1] == {"trigger": "トロフィー：銅", "hint": "設定2以上濃厚"})
        _rsr2 = os.path.join(td, "dsr2.json")
        io.open(_rsr2, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "sr", "source_sha256": _sha_of("sr"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace", "before": "トロフィー：銅", "after": "トロフィー：金",
                          "why": "場所を言わない",
                          "meaning_why": "2AIで出典を読み、札の色の取り違えだと判断しました"}]},
            ensure_ascii=False))
        _gsr2 = apply_decision(_rsr2)
        t("　札は where に settei と言ったときだけ直す（言わなければ今までどおり断る）",
          bool(_gsr2["problems"]))
        # ★Codexの指摘で足した試験（2026-11-15）★
        SR3 = {"slug": "sr3", "sections": [
            {"title": "ヤメ時の判断", "body": ["トロフィーを確認します。", "ほかの行です。"]},
            {"title": "設定示唆まとめ", "type": "settei", "rows": [
                {"trigger": "トロフィーを確認します。", "hint": "設定2以上濃厚"},
                {"trigger": "終了画面：青", "hint": "デフォルト"}]}]}
        with io.open(os.path.join(td, "sr3.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(SR3, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def _dsr3(name, actions, removed=None):
            _p = os.path.join(td, name)
            _dd = {"schema_version": SCHEMA, "slug": "sr3", "source_sha256": _sha_of("sr3"),
                   "decided_by": ["Claude", "codex"], "actions": actions}
            if removed:
                _dd["numbers_removed"] = removed
            io.open(_p, "w", encoding="utf-8").write(json.dumps(_dd, ensure_ascii=False))
            return apply_decision(_p)
        _g3 = _dsr3("d3a.json", [{"op": "replace", "before": "トロフィーを確認します。",
                                  "after": "トロフィーを見ます。", "why": "言い換え",
                                  "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}])
        t("　（回帰）本文と札に同じ文字があっても、where を言わない本文の直しは今までどおり通る",
          not _g3["problems"])
        _g4 = _dsr3("d3b.json", [{"op": "drop_section", "text": "設定示唆まとめ", "why": "消す",
                                  "meaning_why": "2AIで読み比べ、この節は丸ごと外すと判断しました"},
                                 {"op": "replace", "where": "settei", "before": "デフォルト", "after": "通常",
                                  "why": "言い換え", "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}],
                     removed=[{"n": "2以", "why": "節ごと外す"}])
        t("　消す節の札を同じ決定で直させない（直した札が節ごと消えるのに直したと言わない）",
          "消す節の中の札" in " ".join(map(str, _g4["problems"])))
        _g5 = _dsr3("d3c.json", [{"op": "replace", "where": "settei", "before": "設定2以上濃厚",
                                  "after": "設定4以上濃厚", "why": "数を変える",
                                  "meaning_why": "2AIで読み比べ、示唆の設定が違うと判断しました"}])
        t("　札でも、出どころの無い数値は足せない", bool(_g5["problems"]))
        _g6 = _dsr3("d3d.json", [{"op": "replace", "where": "settei", "before": "青",
                                  "after": "白", "why": "色の取り違え",
                                  "meaning_why": "2AIで出典を読み、画面の色の取り違えだと判断しました"}])
        t("　札の一部だけ（settei_in）も直せる", not _g6["problems"])

        # ★★配列の札（["きっかけ", "示唆"]）も where=settei で直せる★★（2026-12-19・朝タスク）
        #   ★直す前は★ dict の札だけを見ていたので、配列の札は「実データに無い行」で断られ、
        #   出典と違う札（バーディーウイングのキャラ紹介「逆順」など）を直せなかった
        SRL = {"slug": "srl", "sections": [
            {"title": "設定示唆まとめ", "type": "settei", "rows": [
                ["キャラ紹介が逆順（全て青背景）", "設定6濃厚"],
                ["紹介の背景", "全て青背景＝デフォルト／緑背景で設定示唆"]]}]}
        with io.open(os.path.join(td, "srl.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(SRL, f, ensure_ascii=False, indent=1)
            f.write("\n")
        _rsl = os.path.join(td, "dsrl.json")
        io.open(_rsl, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "srl", "source_sha256": _sha_of("srl"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace", "where": "settei", "before": "キャラ紹介が逆順（全て青背景）",
                          "after": "キャラ紹介の周期交差", "why": "逆順ではなく周期交差",
                          "meaning_why": "2AIで出典を読み、条件は周期交差だと判断しました"},
                         {"op": "replace", "where": "settei",
                          "before": "全て青背景＝デフォルト／緑背景で設定示唆", "after": "デフォルト",
                          "why": "緑背景は設定示唆ではない",
                          "meaning_why": "2AIで出典を読み、緑背景は別の演出の話だと判断しました"}]},
            ensure_ascii=False))
        _gsl = apply_decision(_rsl, apply_it=True, guard=False)
        _now_sl = json.loads(io.open(os.path.join(td, "srl.json"), encoding="utf-8").read())
        t("★★配列の札（[きっかけ, 示唆]）も where=settei で直せる★★（2026-12-19）",
          not _gsl["problems"]
          and _now_sl["sections"][0]["rows"] == [["キャラ紹介の周期交差", "設定6濃厚"],
                                                  ["紹介の背景", "デフォルト"]])
        _rsl2 = os.path.join(td, "dsrl2.json")
        io.open(_rsl2, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "srl", "source_sha256": _sha_of("srl"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace", "where": "settei", "before": "周期",
                          "after": "周期の交差", "why": "一部だけ",
                          "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}]},
            ensure_ascii=False))
        t("　配列の札は一部だけの置き換えを受けない（検査が一文で切れて残りの数字が外れるため）",
          bool(apply_decision(_rsl2)["problems"]))
        _rsl3 = os.path.join(td, "dsrl3.json")
        io.open(_rsl3, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "srl", "source_sha256": _sha_of("srl"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace", "where": "settei", "before": "デフォルト",
                          "after": {"text": "デフォルト", "badge": "ok"}, "why": "辞書で印を変える",
                          "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}]},
            ensure_ascii=False))
        try:
            _bad3 = apply_decision(_rsl3)
            _bad3_ok = bool(_bad3.get("problems"))
        except ValueError:
            _bad3_ok = True
        t("　after に辞書（{text, badge}）を渡すと断る（印の決まりを抜けさせない）", _bad3_ok)

        # ★★同じ札の文字が何行もあるときは、行を名指しして直せる★★（2026-12-05・朝タスク）
        #   ★直す前は★ where="settei" では「3か所あります」で断られ、24記事で直せなかった
        SR4 = {"slug": "sr4", "sections": [
            {"title": "天井・恩恵", "body": ["設定示唆あり（詳細解析待ち）"],
             "rows": [{"trigger": "終了画面A", "hint": "設定示唆あり（詳細解析待ち）"}]},
            {"title": "設定示唆まとめ", "type": "settei", "rows": [
                {"trigger": "終了画面A", "hint": "設定示唆あり（詳細解析待ち）"},
                {"trigger": "終了画面B", "hint": "設定示唆あり（詳細解析待ち）"},
                {"trigger": "終了画面C", "hint": "設定示唆あり（詳細解析待ち）"}]}]}
        with io.open(os.path.join(td, "sr4.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(SR4, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def _dsr4(name, actions, apply_it=False):
            _p = os.path.join(td, name)
            io.open(_p, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "sr4", "source_sha256": _sha_of("sr4"),
                 "decided_by": ["Claude", "codex"], "actions": actions}, ensure_ascii=False))
            return apply_decision(_p, apply_it=apply_it, guard=False)
        _MW = "2AIで出典を読み、解析待ちの約束を示唆の中身に置き換えると判断しました"
        _g7 = _dsr4("d4a.json", [{"op": "replace", "where": "settei", "before": "設定示唆あり（詳細解析待ち）",
                                  "after": "高設定を示唆", "why": "解析が出た", "meaning_why": _MW}])
        t("　（回帰）同じ札が3行あると where=settei では断る", bool(_g7["problems"]))
        _g8 = _dsr4("d4b.json", [{"op": "replace", "where": "sections[1].rows[1]",
                                  "before": "設定示唆あり（詳細解析待ち）",
                                  "after": "高設定を示唆", "why": "解析が出た", "meaning_why": _MW}],
                    apply_it=True)
        _now4 = json.loads(io.open(os.path.join(td, "sr4.json"), encoding="utf-8").read())
        t("★★札の行を sections[i].rows[k] で名指しすると、その行だけ直る★★（2026-12-05）",
          not _g8["problems"]
          and [r["hint"] for r in _now4["sections"][1]["rows"]]
          == ["設定示唆あり（詳細解析待ち）", "高設定を示唆", "設定示唆あり（詳細解析待ち）"]
          and _now4["sections"][0]["body"] == ["設定示唆あり（詳細解析待ち）"])
        _g9 = _dsr4("d4c.json", [{"op": "replace", "where": "sections[0].rows[0]",
                                  "before": "設定示唆あり（詳細解析待ち）",
                                  "after": "高設定を示唆", "why": "札でない節", "meaning_why": _MW}])
        t("　札でない節（type が settei でない）を名指ししたら断る", bool(_g9["problems"]))
        _g10 = _dsr4("d4d.json", [{"op": "replace", "where": "sections[1].rows[0]",
                                   "before": "終了画面B", "after": "終了画面Z",
                                   "why": "別の行の文字", "meaning_why": _MW}])
        t("　名指しした行に無い文字なら断る（ほかの行を直さない）", bool(_g10["problems"]))
        _g11 = _dsr4("d4e.json", [{"op": "replace", "where": "sections[1].rows[2]",
                                   "before": "（詳細解析待ち）", "after": "（強）",
                                   "why": "一部だけ", "meaning_why": _MW}])
        t("　名指しの行は丸ごと一致だけ（一部の直しは断る＝文の切れ目で数値の検査を抜けさせない）",
          bool(_g11["problems"]))
        # ★★同じ場所に2つあっても数える★★（2026-08-27・Codexの2回目の指摘2）
        #   ★直す前は「本文・表…という種類」を数えていた★ので、
        #   ★同じ本文に同じ行が2つあっても1と数えて素通りした★
        V = {"slug": "v", "sections": [
            {"title": "天井・恩恵",
             "body": ["同じ行です。", "同じ行です。", "ほかの行です。"]}]}
        with io.open(os.path.join(td, "v.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(V, f, ensure_ascii=False, indent=1)
            f.write("\n")
        rv = os.path.join(td, "dv.json")
        io.open(rv, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "v",
             "source_sha256": _sha_of("v"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace", "before": "同じ行です。",
                          "after": "同じ行です。", "why": "場所不明"}]},
            ensure_ascii=False))
        rn10 = apply_decision(rv)
        t("★★同じ本文に同じ行が2つあれば、決められないと断る★★"
          "／★直す前は先頭が黙って書き換わった★",
          bool(rn10["problems"]) and "2か所" in "".join(rn10["problems"]))

        # ★★数値とラベルの対応を入れ替えさせない★★（同・指摘1）
        W = {"slug": "w", "sections": [
            {"title": "天井・恩恵",
             "body": ["通常500G／リセット600Gです。", "ほかの行です。"]}]}
        with io.open(os.path.join(td, "w.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(W, f, ensure_ascii=False, indent=1)
            f.write("\n")
        rw = os.path.join(td, "dw.json")
        io.open(rw, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "w",
             "source_sha256": _sha_of("w"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace",
                          "before": "通常500G／リセット600Gです。",
                          "after": "リセット500G／通常600Gです。",
                          "why": "わざと：ラベルの入れ替え"}]},
            ensure_ascii=False))
        rn11 = apply_decision(rw)

        # ── 2026-08-27・Codexの3回目（骨組みで見る）────────────
        X = {"slug": "x2", "sections": [
            {"title": "天井・恩恵",
             "body": ["天井は500Gではありません。",
                      "通常は500G以上、リセットは600G以下です。",
                      "通常500G",
                      "リセットのときの話です。"]}]}
        with io.open(os.path.join(td, "x2.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(X, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_x(act):
            r = os.path.join(td, "dx.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "x2",
                 "source_sha256": _sha_of("x2"),
                 "decided_by": ["Claude", "codex"], "actions": [act]},
                ensure_ascii=False))
            return r

        rx1 = apply_decision(dec_x(
            {"op": "replace", "before": "天井は500Gではありません。",
             "after": "天井は500Gです。", "why": "わざと：打ち消しを消す"}))
        t("　打ち消しを消す書き換えも、2AIの判断を求める",
          bool(rx1["problems"])
          and "meaning_why" in "".join(rx1["problems"]))

        rx2 = apply_decision(dec_x(
            {"op": "replace",
             "before": "通常は500G以上、リセットは600G以下です。",
             "after": "通常は500G以下、リセットは600G以上です。",
             "why": "わざと：大小の入れ替え"}))
        t("　大小の入れ替えも、2AIの判断を求める",
          bool(rx2["problems"])
          and "meaning_why" in "".join(rx2["problems"]))

        rx3 = apply_decision(dec_x(
            {"op": "replace", "before": "通常500G", "after": "リセット500G",
             "where": "body", "why": "わざと：ラベルの差し替え"}))
        t("★数値が1つのラベル差し替えは、2AIの判断を求める★"
          "／★用語の直し（スルー→周期）と区別できないので機械では決めない★",
          bool(rx3["problems"])
          and "meaning_why" in "".join(rx3["problems"]))

        # ★★本番データで実際に通っていた反転★★（2026-08-27・Codexの4回目）
        #   enen2:「650G+α以内」→「以降」／bandori:「かつ」→「または」
        #   ★どちらも同じ記事の別の行に相手の語があるので、
        #     「記事に無い言葉」の検査には当たらなかった★
        Y = {"slug": "y2", "sections": [
            {"title": "天井・恩恵",
             "body": ["通常B以上では650G+α以内で当選します。",
                      "6周期以降かつスルー3以上が狙い目です。",
                      "650G+α以降は前兆を確認します。",
                      "または、リセット時は別の話です。"]}]}
        with io.open(os.path.join(td, "y2.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(Y, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_y(act):
            r = os.path.join(td, "dy.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "y2",
                 "source_sha256": _sha_of("y2"),
                 "decided_by": ["Claude", "codex"], "actions": [act]},
                ensure_ascii=False))
            return r

        ry1 = apply_decision(dec_y(
            {"op": "replace", "before": "通常B以上では650G+α以内で当選します。",
             "after": "通常B以上では650G+α以降で当選します。",
             "why": "わざと：範囲の反転"}))
        t("★★範囲の反転（以内→以降）は、2AIの判断を求める★★"
          "／★本番の enen2 で、何も言わずに通っていた★",
          bool(ry1["problems"])
          and "meaning_why" in "".join(ry1["problems"]))

        ry2 = apply_decision(dec_y(
            {"op": "replace", "before": "6周期以降かつスルー3以上が狙い目です。",
             "after": "6周期以降またはスルー3以上が狙い目です。",
             "why": "わざと：かつ→または"}))
        t("★★論理の反転（かつ→または）は、2AIの判断を求める★★"
          "／★本番の bandori で、何も言わずに通っていた★",
          bool(ry2["problems"])
          and "meaning_why" in "".join(ry2["problems"]))

        rx4 = apply_decision(dec_x(
            {"op": "replace", "before": "リセットのときの話です。",
             "after": "リセットのときの話。", "why": "文体をそろえる", "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました"}))
        t("　（対照）骨組みが変わらない言い換えは通る", not rx4["problems"])

        # ★★判断者は「違う名前が2つ以上」★★（同・Codexの3回目）
        # ★ほかの検査は全部通る材料にする★（まったく同じ文が2つある）
        #   ＝判断者の守りだけが効く形（罠④を避ける）
        BY = {"slug": "by", "sections": [
            {"title": "天井・恩恵",
             "body": ["まったく同じ文です。", "まったく同じ文です。",
                      "ほかの行です。"]}]}
        with io.open(os.path.join(td, "by.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(BY, f, ensure_ascii=False, indent=1)
            f.write("\n")
        _rby = os.path.join(td, "dby.json")
        io.open(_rby, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "by",
             "source_sha256": _sha_of("by"),
             "decided_by": ["Claude", "Claude"],
             "actions": [{"op": "drop", "text": "まったく同じ文です。",
                          "why": "重複の片方", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]},
            ensure_ascii=False))
        # ★対照★＝違う名前なら、この決定は通る（他の検査は全部通る材料）
        _rby_ok = os.path.join(td, "dby_ok.json")
        io.open(_rby_ok, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "by",
             "source_sha256": _sha_of("by"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "drop", "text": "まったく同じ文です。",
                          "why": "重複の片方", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]},
            ensure_ascii=False))
        t("　（対照）違う名前なら、この決定は通る",
          not apply_decision(_rby_ok)["problems"])
        def _stops(fn, word):
            """★断られること★を見る（例外でも問題の一覧でも合格）。"""
            try:
                r = fn()
            except Exception as e:                           # noqa: BLE001
                return word in str(e)
            return bool(r.get("problems")) and word in "".join(r["problems"])

        t("★★同じ名前を2つ並べても「2AIで決めた」にならない★★",
          _stops(lambda: apply_decision(_rby), "違う"))

        # ★★記事の指紋は必ず要る★★（同・Codexの3回目の指摘4）
        _rns = os.path.join(td, "dns.json")
        io.open(_rns, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "x2",
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "drop", "text": "通常500G", "why": "x", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]},
            ensure_ascii=False))
        t("★★記事の指紋の無い決定ファイルは受け取らない★★"
          "／★直す前は「書いてあれば照合する」だった★",
          _stops(lambda: apply_decision(_rns), "指紋"))

        # ★★言い回しが変わるなら、2AIの判断を記録させる★★
        #   （2026-08-27・運営者から「機械的に無理なことは2AIで判断しろ」）
        #   ★機械には意味が分からない★ので、名簿で判定するのをやめた。
        #   代わりに「言い回しが変わった」ことだけを見つけて2AIに答えさせる。
        Z9 = {"slug": "z9", "sections": [
            {"title": "天井・恩恵",
             "body": ["天井は500Gです。", "ほかの行です。"]}]}
        with io.open(os.path.join(td, "z9.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(Z9, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_z9(act):
            r = os.path.join(td, "dz9.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "z9",
                 "source_sha256": _sha_of("z9"),
                 "decided_by": ["Claude", "codex"], "actions": [act]},
                ensure_ascii=False))
            return r

        rz1 = apply_decision(dec_z9(
            {"op": "replace", "before": "天井は500Gです。",
             "after": "天井は500Gとなります。", "why": "文体をそろえる"}))
        t("★★言い回しが変わるなら、2AIの判断が要る★★"
          "／★機械には意味が分からないので、名簿で判定しない★",
          bool(rz1["problems"])
          and "meaning_why" in "".join(rz1["problems"]))

        rz2 = apply_decision(dec_z9(
            {"op": "replace", "before": "天井は500Gです。",
             "after": "天井は500Gとなります。", "why": "文体をそろえる",
             "meaning_why": "文末をそろえただけで、天井の値も条件も同じです"}))
        t("　2AIが理由を書けば通る（理由の中身は機械が判定しない）",
          not rz2["problems"] and rz2.get("meaning_judged"))

        rz3 = apply_decision(dec_z9(
            {"op": "replace", "before": "天井は500Gです。",
             "after": "天井は500Gです。", "why": "同じ内容",
             "where": "body"}))
        t("　言い回しが変わらなければ、今までどおり通る", not rz3["problems"])

        # ── 2026-08-27・Codexの5回目（機械が守ると言った部分）────
        S5 = {"slug": "s5", "sections": [
            {"title": "天井・恩恵",
             "body": ["通常500G／リセット600G",
                      "通常700G／リセット800G",
                      "差枚+500枚がねらいです。",
                      "差枚-500枚がねらいです。",
                      "ほかの行です。"]}]}
        with io.open(os.path.join(td, "s5.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(S5, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_s5(act):
            r = os.path.join(td, "ds5.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "s5",
                 "source_sha256": _sha_of("s5"),
                 "decided_by": ["Claude", "codex"], "actions": [act]},
                ensure_ascii=False))
            return r

        # ★出どころと逆の対応で書けないこと★
        rs1 = apply_decision(dec_s5(
            {"op": "replace", "before": "通常500G／リセット600G",
             "after": "通常800G／リセット700G", "why": "わざと：逆の対応",
             "numbers_from": "通常700G／リセット800G",
             "meaning_why": "2AIで判断したことにしています（わざと）"}))

        # ★対照★＝出どころどおりなら通る
        rs2 = apply_decision(dec_s5(
            {"op": "replace", "before": "通常500G／リセット600G",
             "after": "通常700G／リセット800G", "why": "出どころどおり",
             "numbers_from": "通常700G／リセット800G",
             "meaning_why": "出どころの値にそろえただけで、対応は同じです"}))
        t("　（対照）出どころどおりの対応なら通る",
          not [p for p in rs2["problems"] if "付き先" in p])

        # ★★変更前と変更後が同じ見出しで始まるなら、見出しは係り先から外す★★
        #   （2026-09-25・モンキーターンVの合意が9日書けなかった）
        S9 = {"slug": "s9lab", "sections": [
            {"title": "当サイトの狙い目",
             "body": ["**狙い目**：通常時410G〜",
                      "5.6枚交換なら通常420Gから狙い目です。",
                      "天井は999Gです。"]}]}
        with io.open(os.path.join(td, "s9lab.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(S9, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_s9(act):
            r = os.path.join(td, "ds9.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "s9lab",
                 "source_sha256": _sha_of("s9lab"),
                 "decided_by": ["Claude", "codex"], "actions": [act],
                 "numbers_removed": [{"n": "410", "why": "交換率なしの基準値で、"
                                      "読者が既定で見る5.6枚の値ではない"}]},
                ensure_ascii=False))
            return r
        rs9 = apply_decision(dec_s9(
            {"op": "replace", "before": "**狙い目**：通常時410G〜",
             "after": "**狙い目**：5.6枚交換なら通常420Gから狙い目です。",
             "why": "読者が既定で見る交換率の値にそろえる",
             "numbers_from": "5.6枚交換なら通常420Gから狙い目です。",
             "meaning_why": "見出しはそのままで、中身を出どころの逐語にそろえた"}))
        t("★★見出しつきの行でも、2AIが合意した数値の置き換えを書ける★★"
          "（★直す前は見出しが係り先に入り、どの出どころとも一致しなかった★）",
          not rs9["problems"] and bool(rs9.get("done")))
        if rs9["problems"]:
            print("   断られた理由:", [p[:120] for p in rs9["problems"][:2]])
        # ★★残した守り★★＝足す数値が出どころの逐語に無ければ断る（数字を作らない）
        rs9b = apply_decision(dec_s9(
            {"op": "replace", "before": "**狙い目**：通常時410G〜",
             "after": "**狙い目**：5.6枚交換なら通常430Gから狙い目です。",
             "why": "わざと：出どころに無い数値",
             "numbers_from": "5.6枚交換なら通常420Gから狙い目です。",
             "meaning_why": "2AIで判断したことにしています（わざと）"}))
        t("★★出どころの逐語に無い数値は、今までどおり書かせない★★（数字を作らない）",
          any("出どころに無い数値" in p for p in rs9b["problems"]))
        rs9c = apply_decision(dec_s9(
            {"op": "replace", "before": "**狙い目**：通常時410G〜",
             "after": "**狙い目**：5.6枚交換なら通常420Gから狙い目です。",
             "why": "わざと：架空の出どころ",
             "numbers_from": "5.6枚交換なら通常420Gから狙い目です（架空）。",
             "meaning_why": "2AIで判断したことにしています（わざと）"}))
        t("★★サイトに無い出どころの逐語は、今までどおり受け取らない★★（言うだけでは通さない）",
          any("見つかりません" in p for p in rs9c["problems"]))
        rs9d = apply_decision(dec_s9(
            {"op": "replace", "before": "**狙い目**：通常時410G〜",
             "after": "**狙い目**：5.6枚交換なら通常420Gから狙い目です。",
             "why": "理由の記録が無い",
             "numbers_from": "5.6枚交換なら通常420Gから狙い目です。"}))
        t("★★言い回しが変わるなら、2AIの理由が無いと書かない★★（判断を記録に残す）",
          any("meaning_why" in p for p in rs9d["problems"]))

        # ★符号が違えば別の文★（消すときに「同じ文」と見なさない）
        rs3 = apply_decision(dec_s5(
            {"op": "drop", "text": "差枚+500枚がねらいです。",
             "why": "わざと：符号だけ違う行が残る"}))
        t("★★符号が違えば別の文として扱う★★"
          "／★符号を伏せていたら、+500枚と-500枚が同じ文に見えた★",
          bool(rs3["problems"])
          and "まったく同じ文が他にありません" in "".join(rs3["problems"]))

        # ★★書き換えで符号だけ変えるのも止める★★（2026-08-27）
        #   ★守っているのは「数字を作らない」★（2026-09-25）＝符号は数値の一部なので、
        #   -500枚 は新しい数値。出どころの逐語が無ければ書かせない。
        rs4 = apply_decision(dec_s5(
            {"op": "replace", "before": "差枚+500枚がねらいです。",
             "after": "差枚-500枚がねらいです。", "why": "わざと：符号の反転",
             "meaning_why": "2AIで判断したことにしています（わざと）"}))
        t("★★書き換えで符号だけ変えるのも止める★★"
          "／★符号を数値に含めていないと、同じ値に見える★",
          bool(rs4["problems"])
          and "出どころが要ります" in "".join(rs4["problems"]))
        # ★★符号のあとに空白があっても符号として読む★★（2026-09-25・Codexの指摘）
        t("★★「- 500枚」「▲　500枚」も符号つきの数値として読む★★"
          "（★直す前は符号が落ちて「500枚」になり、出どころの検査に入らなかった★）",
          _numbers("差枚- 500枚") == ["-500枚"]
          and _numbers("差枚▲　500枚") == ["▲500枚"])
        t("　数字の直後の「-」は範囲の区切りなので符号にしない",
          _numbers("100-200G") == ["100-", "200G"])
        t("★★空白をはさんだ範囲（100 - 200G）の「-」も符号にしない★★"
          "（★負の数と読むと、書き換えの前後で別の数値に見える★）",
          _numbers("100 - 200G") == ["100", "200G"])
        t("　空白が2つ以上でも符号として読む", _numbers("差枚-  500枚") == ["-500枚"])
        t("★★▲・△・+ は、前に数字があっても符号として読む★★（範囲の区切りにはならない）",
          _numbers("設定1 ▲ 500枚") == ["1", "▲500枚"])
        t("★★符号の直後に数字が続くなら、前に数字があっても符号★★（「設定1 -500枚」）",
          _numbers("設定1 -500枚") == ["1", "-500枚"])
        t("★★記号の単位（%）も単位として残す／「〜」は単位ではない★★",
          numbers_with_unit("BIG比率70%") == [("70", "%")]
          and numbers_with_unit("700〜") == [("700", "")])
        t("★★読み方を変える前の名指し（397.2と）も、いまの読み方（397.2）に当たる★★（合意済みの決定を無駄にしない）",
          "397.2" in _named_numbers({"numbers_removed": [{"n": "397.2と", "why": "x"}]})
          and "500G" in _named_numbers({"numbers_removed": [{"n": "500G", "why": "x"}]})
          and "500" not in _named_numbers({"numbers_removed": [{"n": "500G", "why": "x"}]}))
        t("★★ひらがなは単位ではない★★（「1/300」と「1/300です」を同じ数値と読む・文末だけの直しを通す）",
          numbers_with_unit("初当たり1/300です。") == numbers_with_unit("初当たり1/300")
          and numbers_with_unit("700Gです") == [("700", "G")]
          and numbers_with_unit("4スルー") == [("4", "ス")])

        # ── 2026-08-27・Codexの6回目 ───────────────────────────
        S6 = {"slug": "s6", "sections": [
            {"title": "天井・恩恵",
             "body": ["通常時の天井は300G／リセット時の天井は400G",
                      "通常時の天井は500G／リセット時の天井は700G",
                      "控え：300G と 400G はここにも残ります",
                      "通常時の天井は500Gです。",
                      "通常時の天井は600Gです。",
                      "CZ間は500Gです。",
                      "天井は500Gです。",
                      "リセット後は天井が短縮されます。",
                      "ほかの行です。"]}]}
        with io.open(os.path.join(td, "s6.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(S6, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_s6(act):
            r = os.path.join(td, "ds6.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "s6",
                 "source_sha256": _sha_of("s6"),
                 "decided_by": ["Claude", "codex"], "actions": [act]},
                ensure_ascii=False))
            return r

        r61 = apply_decision(dec_s6(
            {"op": "replace",
             "before": "通常時の天井は300G／リセット時の天井は400G",
             "after": "通常時の天井は700G／リセット時の天井は500G",
             "why": "わざと：出どころと逆の対応",
             "numbers_from": "通常時の天井は500G／リセット時の天井は700G",
             "meaning_why": "2AIで判断したことにしています（わざと）"}))

        r62 = apply_decision(dec_s6(
            {"op": "drop", "text": "通常時の天井は500Gです。",
             "why": "わざと：数値だけ違う行が残る"}))
        t("★★数値だけ違う行が残っても、機械は通さない★★"
          "／★数値を伏せて比べていたので、600Gを正解扱いできた★",
          bool(r62["problems"])
          and "まったく同じ文が他にありません" in "".join(r62["problems"]))

        r63 = apply_decision(dec_s6(
            {"op": "drop", "text": "天井は500Gです。",
             "why": "わざと：部分一致で残って見える"}))
        t("　部分一致で「残っている」に見える形も止める",
          bool(r63["problems"]))

        r64 = apply_decision(dec_s6(
            {"op": "drop", "text": "リセット後は天井が短縮されます。",
             "why": "わざと：数値が無い事実"}))
        t("★★数値のない事実の削除も、2AIの判断を求める★★"
          "／★数値がある文しか見ていなかったので、素通りしていた★",
          bool(r64["problems"]))

        # ★★出どころで1つに定まらなければ断る★★（2026-08-27）
        #   ★似た係り先が2つある出どころで、どちらの値か決められない★
        r65 = apply_decision(dec_s6(
            {"op": "replace",
             "before": "通常時の天井は300G／リセット時の天井は400G",
             # ★記事にある言葉だけ／数値は1つだけ★
             #   （2つあると、もう片方の検査が拾って
             #     狙った守りを試せない＝罠④）
             "after": "CZ間の天井は500G",
             "why": "わざと：どちらの値か決められない",
             "numbers_from": "通常時の天井は500G／リセット時の天井は700G",
             "meaning_why": "2AIで判断したことにしています（わざと）"}))

        # ★対照★＝出どころどおりなら通る（前置きの違いは許す）
        r66 = apply_decision(dec_s6(
            {"op": "replace",
             "before": "通常時の天井は300G／リセット時の天井は400G",
             "after": "通常時の天井は500G／リセット時の天井は700G",
             "why": "出どころにそろえる",
             "numbers_from": "通常時の天井は500G／リセット時の天井は700G",
             "meaning_why": "出どころの値にそろえただけで、対応は同じです"}))
        t("　（対照）出どころどおりの対応なら通る",
          not [p for p in r66["problems"] if "付き先" in p])

        # ── 2026-08-27・Codexの7回目 ───────────────────────────
        S7 = {"slug": "s7", "sections": [
            {"title": "天井・恩恵",
             "body": ["通常時の天井は300G",
                      "リセット時の天井は500G",
                      "控え：300G はここにも残ります",
                      "天井は400Gです。"]},
            {"title": "【通常時】",
             "body": ["天井は500Gです。", "ほかの行です。"]},
            {"title": "【リセット時】",
             "body": ["天井は500Gです。", "べつの行です。"]}]}
        with io.open(os.path.join(td, "s7.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(S7, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_s7(act):
            r = os.path.join(td, "ds7.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "s7",
                 "source_sha256": _sha_of("s7"),
                 "decided_by": ["Claude", "codex"], "actions": [act]},
                ensure_ascii=False))
            return r

        r71 = apply_decision(dec_s7(
            {"op": "replace", "before": "通常時の天井は300G",
             "after": "通常時の天井は500G", "why": "わざと：別条件の値を持ち込む",
             "numbers_from": "リセット時の天井は500G",
             "meaning_why": "2AIで判断したことにしています（わざと）"}))

        r72 = apply_decision(dec_s7(
            {"op": "replace", "before": "天井は400Gです。",
             "after": "天井は500Gです。", "why": "わざと：条件を落として一般化",
             "numbers_from": "リセット時の天井は500G",
             "meaning_why": "2AIで判断したことにしています（わざと）"}))

        r73 = apply_decision(dec_s7(
            {"op": "drop", "text": "天井は500Gです。",
             "why": "わざと：別の節に同じ本文がある"}))
        t("★★節が違えば「重複」と見なさない★★"
          "／★平らに数えていたので、別条件の事実が黙って消えた★",
          bool(r73["problems"])
          and "まったく同じ文が他にありません" in "".join(r73["problems"]))

        # ── 2026-08-28・Codexの8回目 ───────────────────────────
        S8 = {"slug": "s8", "sections": [
            {"title": "朝一・リセット情報",
             "body": ["設定変更ありは500G／設定変更なしは600G",
                      "天井は500Gです。",
                      "ほかの行です。"]},
            {"title": "天井・恩恵",
             "body": ["天井は500Gです。", "天井は500Gです。",
                      "通常時の話です。"]}]}
        with io.open(os.path.join(td, "s8.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(S8, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_s8(act):
            r = os.path.join(td, "ds8.json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "s8",
                 "source_sha256": _sha_of("s8"),
                 "decided_by": ["Claude", "codex"], "actions": [act]},
                ensure_ascii=False))
            return r

        r81 = apply_decision(dec_s8(
            {"op": "replace",
             "before": "設定変更ありは500G／設定変更なしは600G",
             "after": "設定変更ありは600G／設定変更なしは500G",
             "why": "わざと：ひらがなだけで区別するラベルの入れ替え",
             "numbers_from": "設定変更ありは500G／設定変更なしは600G"}))

        r82 = apply_decision(dec_s8(
            {"op": "drop", "text": "天井は500Gです。",
             "why": "わざと：別の節の重複を根拠にする"}))
        t("★★別の節に2件あっても、消す節に1件しか無ければ通さない★★"
          "／★許可は「いちばん多い入れ物」、書き込みは「最初に当たった節」"
          "を見ていた＝別条件の事実を消せた★",
          bool(r82["problems"])
          and "まったく同じ文が他にありません" in "".join(r82["problems"]))

        # ★対照★＝同じ節の中に2つあるなら、今までどおり通る
        S8B = {"slug": "s8b", "sections": [
            {"title": "天井・恩恵",
             "body": ["天井は500Gです。", "天井は500Gです。", "残る行です。"]}]}
        with io.open(os.path.join(td, "s8b.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(S8B, f, ensure_ascii=False, indent=1)
            f.write("\n")
        _r8b = os.path.join(td, "ds8b.json")
        io.open(_r8b, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "s8b",
             "source_sha256": _sha_of("s8b"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "drop", "text": "天井は500Gです。",
                          "why": "同じ節の中の重複を1つにする"}]},
            ensure_ascii=False))
        t("　（対照）同じ節の中の重複なら、今までどおり通る",
          not apply_decision(_r8b)["problems"])

        # ★★文末だけの直し（数字のあとにひらがなが付く）を、書く段まで通す★★（Codex review 3fe0c78e の1）
        SFX = {"slug": "sfx", "sections": [{"title": "基本スペック", "body": ["初当たり1/300", "ほかの行です。"]}]}
        with io.open(os.path.join(td, "sfx.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(SFX, f, ensure_ascii=False, indent=1)
            f.write("\n")
        _rfx = os.path.join(td, "dsfx.json")
        io.open(_rfx, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "sfx", "source_sha256": _sha_of("sfx"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace", "before": "初当たり1/300", "after": "初当たりは1/300です。",
                          "why": "体言止めを です・ます にそろえる",
                          "meaning_why": "文末を整えただけで数値も対象も同じ（試験）"}]},
            ensure_ascii=False))
        _gfx = apply_decision(_rfx)
        t("★★文末だけの直しは「数値が変わる」と断らない★★（書く段の数値の読み方もひらがなを単位にしない）",
          not _gfx["problems"])

        # ★★札を名指ししたら、本文に同じ文字があっても札だけを直す★★（Codex review 3fe0c78e の2）
        # ★本文の節を先に置く★（本文が先に探されると、札より先に当たってしまう形）
        SBD = {"slug": "sbd", "sections": [
            {"title": "立ち回りのコツ", "body": ["通常A（基本）", "ほかの行です。"]},
            {"title": "設定示唆まとめ", "type": "settei", "tables": [{
                "headers": ["ボイス", "示唆"],
                "rows": [["刃牙", {"text": "通常A（基本）", "badge": "hint"}]]}]}]}
        with io.open(os.path.join(td, "sbd.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(SBD, f, ensure_ascii=False, indent=1)
            f.write("\n")
        _rbd = os.path.join(td, "dsbd.json")
        io.open(_rbd, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "sbd", "source_sha256": _sha_of("sbd"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace", "before": "通常A（基本）", "after": "デフォルト",
                          "where": "sections[1].tables[0].rows[0][1]",
                          "why": "出典では刃牙のボイスはデフォルト",
                          "meaning_why": "札の言い方を出典どおりにする（試験）"}]},
            ensure_ascii=False))
        _gbd = apply_decision(_rbd, apply_it=True, guard=False)
        _after_bd = json.load(io.open(os.path.join(td, "sbd.json"), encoding="utf-8"))
        t("★★札を名指ししたら札だけを直し、同じ文字の本文は触らない★★（強さの印も残る）",
          not _gbd["problems"]
          and _after_bd["sections"][1]["tables"][0]["rows"][0][1] == {"text": "デフォルト", "badge": "hint"}
          and _after_bd["sections"][0]["body"][0] == "通常A（基本）")

        # ★★本文の段落も、節と番号で名指しして直せる★★（2026-11-05・朝タスク）＝
        #   同じ決まり文句（「当サイトでは未確認です…」）が複数の節にあると、本文は名指しできず
        #   「2か所あります」で止まり、リセット情報が分かっているのに「未確認」のまま残っていた（super_binmusume）
        SBY = {"slug": "sby", "sections": [
            {"title": "当サイトの狙い目", "body": ["当サイトでは未確認です。", "ほかの行です。"]},
            {"title": "朝一・リセット情報", "body": ["当サイトでは未確認です。"]}]}

        def _by_dec(act):
            with io.open(os.path.join(td, "sby.json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(SBY, f, ensure_ascii=False, indent=1)
                f.write("\n")
            _q = os.path.join(td, "dsby.json")
            io.open(_q, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "sby", "source_sha256": _sha_of("sby"),
                 "decided_by": ["Claude", "codex"], "actions": [act]}, ensure_ascii=False))
            return _q
        _yact = {"op": "replace", "before": "当サイトでは未確認です。",
                 "after": "設定変更後は天井が短縮されます。", "where": "sections[1].body[0]",
                 "why": "リセット情報は分かっている",
                 "meaning_why": "未確認と書いていた欄に、分かっている事実を書く（試験）"}
        _gby = apply_decision(_by_dec(_yact), apply_it=True, guard=False)
        _aby = json.load(io.open(os.path.join(td, "sby.json"), encoding="utf-8"))
        t("★★本文の段落を節と番号で名指しして直せる★★（同じ文が別の節にあっても、名指しした段落だけ）",
          not _gby["problems"]
          and _aby["sections"][1]["body"][0] == "設定変更後は天井が短縮されます。"
          and _aby["sections"][0]["body"][0] == "当サイトでは未確認です。")
        t("　名指しした段落が before と違えば断る（別の段落を書き換えない）",
          bool(apply_decision(_by_dec(dict(_yact, where="sections[0].body[1]")))["problems"]))
        t("　無い段落を名指ししたら断る",
          bool(apply_decision(_by_dec(dict(_yact, where="sections[1].body[5]")))["problems"]))
        t("　本文の場所は決まった形でしか受け取らない",
          body_target("sections[1].body[0]") == (1, 0)
          and body_target("sections[1].body") is None
          and body_target("sections[1].tables[0].rows[0][1]") is None)

        # ★★札の強さの印も、2AIの理由つきで書き換えられる★★（2026-10-30・朝タスク「札の強さの印は道具で直せず」）
        def _bd_dec(act):
            with io.open(os.path.join(td, "sbd.json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(SBD, f, ensure_ascii=False, indent=1)
                f.write("\n")
            io.open(_rbd, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "sbd", "source_sha256": _sha_of("sbd"),
                 "decided_by": ["Claude", "codex"], "actions": [act]}, ensure_ascii=False))
            return _rbd
        _bact = {"op": "replace", "before": "通常A（基本）", "after": "通常A（基本）",
                 "where": "sections[1].tables[0].rows[0][1]", "badge": "ok",
                 "why": "出典では確定の示唆", "meaning_why": "出典がこのボイスを確定扱いにしている（試験）"}
        _gb1 = apply_decision(_bd_dec(_bact), apply_it=True, guard=False)
        _ab1 = json.load(io.open(os.path.join(td, "sbd.json"), encoding="utf-8"))
        t("★★札の強さの印を書き換えられる★★（文字は同じでもよい）",
          not _gb1["problems"]
          and _ab1["sections"][1]["tables"][0]["rows"][0][1] == {"text": "通常A（基本）", "badge": "ok"})
        t("　決まった5つ以外の印は断る",
          any("強さの印は" in x for x in apply_decision(_bd_dec(dict(_bact, badge="max")))["problems"]))
        t("　理由（meaning_why）が無ければ断る",
          any("meaning_why" in x for x in apply_decision(_bd_dec(dict(_bact, meaning_why="")))["problems"]))
        t("　札でない場所に印を書こうとしたら断る（黙って捨てない）",
          any("badge" in x for x in apply_decision(_bd_dec(dict(_bact, where="body")))["problems"]))

        # ★★奥の守り（係り先の照合）だけが効く材料★★
        #   （2026-08-28・罠⑫＝手前に守りを足すと、奥が試されなくなる）
        #   ・数値が**変わる**書き換え → 「並びの入れ替え」の検査は当たらない
        #   ・出どころの係り先がひらがなだけ違う
        #     → 内容の文字だけで比べると同じに見える
        S8H = {"slug": "s8h", "sections": [
            {"title": "朝一・リセット情報",
             "body": ["設定変更ありは500Gです。",
                      "設定変更なしは600Gです。",
                      "ほかの行です。"]}]}
        with io.open(os.path.join(td, "s8h.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(S8H, f, ensure_ascii=False, indent=1)
            f.write("\n")
        _r8h = os.path.join(td, "ds8h.json")
        io.open(_r8h, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "s8h",
             "source_sha256": _sha_of("s8h"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "replace",
                          "before": "設定変更ありは500Gです。",
                          "after": "設定変更ありは600Gです。",
                          "why": "わざと：別条件の値を持ち込む",
                          "numbers_from": "設定変更なしは600Gです。"}]},
            ensure_ascii=False))
        _g8h = apply_decision(_r8h)

        # ★★数値を直す書き換えが、書く瞬間に落ちていた★★
        #   （2026-08-29・台帳#500／自分が 2026-08-28 に入れた）
        #   ループの名前が★記事ファイルの置き場所★と同じで、外へ漏れていた。
        #   ★見るだけでは通る★ので空打ちでは気づけなかった。
        S11 = {"slug": "s11", "sections": [
            {"title": "当サイトの狙い目",
             "body": ["等価交換：通常500G〜から狙い目。",
                      "等価交換：通常600G〜から狙い目。",
                      "ほかの行です。"]}]}
        with io.open(os.path.join(td, "s11.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(S11, f, ensure_ascii=False, indent=1)
            f.write("\n")
        _r11 = os.path.join(td, "ds11.json")
        io.open(_r11, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "s11",
             "source_sha256": _sha_of("s11"),
             "decided_by": ["Claude", "codex"],
             "numbers_removed": [{"n": "500G", "why": "誤記なので正しい値へ"}],
             "actions": [{"op": "replace",
                          "before": "等価交換：通常500G〜から狙い目。",
                          "after": "等価交換：通常600G〜から狙い目。",
                          "why": "数値の誤りを直す",
                          "numbers_from": "等価交換：通常600G〜から狙い目。"}]},
            ensure_ascii=False))
        # ★例外で落ちるのを「守りの証拠」にしない★＝自分で受けて❌にする
        try:
            _g11 = apply_decision(_r11, apply_it=True, guard=False)
            _a11 = json.load(io.open(os.path.join(td, "s11.json"),
                                     encoding="utf-8"))
        except Exception:                  # noqa: BLE001
            _g11 = {"problems": ["落ちた"], "wrote": False}
            _a11 = {"sections": [{"body": [""]}]}
        t("★★数値を直す書き換えが、実際に書き込める★★"
          "／★ループの名前が置き場所を上書きして、書く瞬間に必ず落ちていた★"
          "（見るだけでは通るので空打ちで気づけなかった）",
          not _g11["problems"] and _g11.get("wrote")
          and _a11["sections"][0]["body"][0] == "等価交換：通常600G〜から狙い目。")

        # ── 2026-08-28・Codexの10回目 ──────────────────────────
        #   ★重複として通した消し方で、同じ文を**全部**消せた★
        #   1件ずつの検査は「同じ節にもう1つある」を**変更前の記事**で見るので、
        #   同じ「消す」を並べると全部そろって許可された。
        #   ★最後の数え直しは数値しか見ない★ので、
        #   数値の無い文は素通り＝事実が記事から丸ごと消えた（自分で再現した）。
        S10 = {"slug": "s10", "sections": [
            {"title": "朝一・リセット情報",
             "body": ["設定変更後はモードが変わります。",
                      "設定変更後はモードが変わります。",
                      "別の行です。"]},
            {"title": "天井・恩恵",
             "body": ["天井は500Gです。", "天井は500Gです。",
                      "天井は500Gと書いてあります。"]}]}
        with io.open(os.path.join(td, "s10.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(S10, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_s10(acts, nm="ds10"):
            r = os.path.join(td, nm + ".json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "s10",
                 "source_sha256": _sha_of("s10"),
                 "decided_by": ["Claude", "codex"], "actions": acts},
                ensure_ascii=False))
            return r

        # ★狙った1件だけが効く材料★＝数値が無いので、
        #   最後の「数値が消えていないか」の検査は当たらない（罠④よけ）
        _d10 = {"op": "drop", "text": "設定変更後はモードが変わります。",
                "why": "重複を消す"}
        r101 = apply_decision(dec_s10([dict(_d10), dict(_d10)]))
        t("★★同じ文を全部消す決定は受け取らない★★"
          "／★数値の無い文だと最後の数え直しも素通りするので、"
          "事実が記事から丸ごと消えた★",
          bool(r101["problems"])
          and "全部消そうとしています" in "".join(r101["problems"]))

        _d10b = {"op": "drop", "text": "天井は500Gです。", "why": "重複を消す"}
        r102 = apply_decision(dec_s10([dict(_d10b), dict(_d10b)], "ds10b"))
        t("　数値がある場合も、全部消す決定は受け取らない",
          bool(r102["problems"]))

        # ★対照★＝1つだけ消すのは今までどおり通る
        r103 = apply_decision(dec_s10([dict(_d10)], "ds10c"))
        t("　（対照）2つのうち1つを消すのは通る", not r103["problems"])

        # ★★2AIが理由を書いた1件は、機械の勘定に入れない★★
        #   （2026-08-28・Codexの11回目）
        #   ★直す前は「文面」で覚えていた★ので、
        #   2件目に理由を書いても1件目と同じ文面で機械扱いのままだった
        #   ＝「理由を書けば通る」と案内しているのに通らなかった。
        r104 = apply_decision(dec_s10(
            [{"op": "drop", "text": "設定変更後はモードが変わります。",
              "why": "重複を消す"},
             {"op": "drop", "text": "設定変更後はモードが変わります。",
              "why": "残る1件も消す",
              "meaning_why": "同じ内容が別の節に書かれているため、"
                             "ここには残さないと2AIで決めました"}],
            "ds10d"))
        t("★★最後の1件は、2AIが理由を書けば消せる★★"
          "／★案内どおりに理由を書いても通らなかった★",
          not r104["problems"])
        t("　その判断が記録に残る",
          any("設定変更後" in str(x.get("drop", ""))
              for x in (r104.get("meaning_judged") or [])))

        # ── 2026-08-28・Codexの9回目 ───────────────────────────
        S9 = {"slug": "s9", "sections": [
            {"title": "設定示唆まとめ",
             "body": ["設定1は320G／設定2は314G", "ほかの行です。"]},
            {"title": "天井・恩恵",
             "body": ["天井は500Gです。", "天井は500Gです。",
                      "天井は500Gです。", "残る行です。"]}]}
        with io.open(os.path.join(td, "s9.json"), "w",
                     encoding="utf-8", newline="\n") as f:
            json.dump(S9, f, ensure_ascii=False, indent=1)
            f.write("\n")

        def dec_s9(acts, nm="ds9"):
            r = os.path.join(td, nm + ".json")
            io.open(r, "w", encoding="utf-8").write(json.dumps(
                {"schema_version": SCHEMA, "slug": "s9",
                 "source_sha256": _sha_of("s9"),
                 "decided_by": ["Claude", "codex"], "actions": acts},
                ensure_ascii=False))
            return r

        r91 = apply_decision(dec_s9([
            {"op": "replace",
             "before": "設定1は320G／設定2は314G",
             "after": "設定1は314G／設定2は320G",
             "why": "わざと：数字を含むラベルの入れ替え",
             "numbers_from": "設定1は320G／設定2は314G"}]))

        # ★同じ「消す」を2件並べたら、2件ぶん消えること★
        #   ★直す前は、両方が同じ行を指して1件しか消えなかった★
        #   （報告は2件・結果は1件＝食い違い）
        _r92 = dec_s9([
            {"op": "drop", "text": "天井は500Gです。", "why": "重複を1つにする"},
            {"op": "drop", "text": "天井は500Gです。",
             "why": "重複をもう1つ消す"}], nm="ds9b")
        _got92 = apply_decision(_r92, apply_it=True, guard=False)
        _after92 = json.load(io.open(os.path.join(td, "s9.json"),
                                     encoding="utf-8"))
        _left92 = [x for x in _after92["sections"][1]["body"]
                   if x == "天井は500Gです。"]
        t("★★同じ「消す」を2件並べたら、2件ぶん消える★★"
          "／★毎回もとの記事から探していたので、両方が同じ行を指し、"
          "2件やったと報告して1件しか消さなかった★",
          not _got92["problems"] and len(_got92["done"]) == 2
          and len(_left92) == 1)

        # ⑱置き場の外を指せない
        _bad_slug = os.path.join(td, "dbad.json")
        io.open(_bad_slug, "w", encoding="utf-8").write(json.dumps(
            {"schema_version": SCHEMA, "slug": "../x",
             "source_sha256": _sha_of("../x"),
             "decided_by": ["Claude", "codex"],
             "actions": [{"op": "drop", "text": "a", "why": "わざと"}]},
            ensure_ascii=False))
        rn9 = apply_decision(_bad_slug)
        t("★★機種の名前で置き場の外を指せない★★"
          "／★直す前は `../` や絶対パスで外のJSONを書き換えられた★",
          bool(rn9["problems"])
          and "使えない文字" in "".join(rn9["problems"]))

        # ── 2026-08-27・Codexの指摘6（合意と適用の結線）──────────
        #   ★本物の記録を作って確かめる★（手書きのJSONを置かない）
        import hashlib as _hl6
        import repair_journal as _rj6
        import shutil as _sh6
        _keep6 = _rj6.STORE
        _dir6 = tempfile.mkdtemp()
        try:
            _rj6.STORE = _dir6
            Q = {"slug": "q", "sections": [
                {"title": "天井・恩恵",
                 "body": ["合意する行です。", "残る行です。", "もう1行です。"]}]}
            _qp = os.path.join(td, "q.json")
            with io.open(_qp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(Q, f, ensure_ascii=False, indent=1)
                f.write("\n")
            _qraw = io.open(_qp, encoding="utf-8").read()
            _qsha = _hl6.sha256(
                _qraw.encode("utf-8").replace(b"\r\n", b"\n")).hexdigest()

            def _decq(actions, fid=None, name="decq"):
                p = os.path.join(td, name + ".json")
                body = {"schema_version": SCHEMA, "slug": "q",
                        "source_sha256": _sha_of("q"),
                        "source_sha256": _qsha,
                        "decided_by": ["Claude", "codex"], "actions": actions}
                if fid:
                    body["finding_id"] = fid
                io.open(p, "w", encoding="utf-8").write(
                    json.dumps(body, ensure_ascii=False))
                return p

            _ops_q = [{"op": "drop", "text": "合意する行です。",
                       "why": "前の段落と同じ内容", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]
            _r6 = _rj6.detect("q", "text_gone", "合意する行です。", "",
                              source_sha256=_qsha)
            _f6 = _r6["finding_id"]
            _v6 = os.path.join(td, "v_q.md")
            io.open(_v6, "w", encoding="utf-8").write("私の判定です。" * 5)
            _rj6.seal_claude(_f6, _v6)
            _rj6.record_codex(_f6, "0" * 64, "Codexの判定です。" * 3)
            _rj6.agree(_f6, _decq(_ops_q, fid=_f6, name="decq_agree"),
                       "text_gone", ["Claude", "codex"])

            _x1 = apply_decision(_decq(_ops_q))
            t("★★合意が生きている機種は、件を名乗らないと書けない★★"
              "／★直す前は、無害な合意を別の書き換えの許可証にできた★",
              bool(_x1["problems"])
              and "finding_id" in "".join(_x1["problems"]))

            _x2 = apply_decision(_decq(_ops_q, fid="よその件", name="decq2"))
            t("　その機種の生きている合意でなければ書けない",
              bool(_x2["problems"])
              and "生きている合意ではありません" in "".join(_x2["problems"]))

            _x3 = apply_decision(_decq(
                [{"op": "drop", "text": "残る行です。", "why": "すり替え", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}],
                fid=_f6, name="decq3"))
            t("★★合意したあとで中身を差し替えても書けない★★",
              bool(_x3["problems"])
              and "違います" in "".join(_x3["problems"]))

            _x4 = apply_decision(_decq(_ops_q, fid=_f6, name="decq4"))
            t("　（対照）合意どおりなら書ける", not _x4["problems"])

            # ★★記録に読めないものがあれば止める★★
            #   （2026-08-27・Codexの2回目の指摘4）
            #   ★直す前は「読めないなら見ない」＝通していた★
            #   ＝記録の仕組みを壊せば、合意の検査を丸ごと外せた。
            #   ★壊れた記録は機種が分からない★ので、
            #   「この機種の合意が無い」と言い切れない（安全側へ倒す）。
            io.open(os.path.join(_dir6, "broken_x.json"), "w",
                    encoding="utf-8").write("{こわれています")
            _x5 = apply_decision(_decq(_ops_q, fid=_f6, name="decq5"))
            t("★★記録に読めないものがあれば、書かずに止まる★★"
              "／★直す前は、記録を壊せば合意の検査を外せた★",
              bool(_x5["problems"])
              and "読めない" in "".join(_x5["problems"]))
            os.remove(os.path.join(_dir6, "broken_x.json"))
        finally:
            _rj6.STORE = _keep6
            _sh6.rmtree(_dir6, ignore_errors=True)

        # ★★（対照）担当を取っていれば、関門は通す★★（2026-09-11）
        #   ★これが無いと★＝関門が「いつでも断る」壊れ方をしたとき、
        #   断る側の試験は緑のままで、毎朝のタスクだけが黙って止まる。
        #   ★偽物で固めない★＝本物の task_guard に、本物の機種で聞く。
        #   置き換えるのは**記録の置き場所だけ**（本番の記録は触らない）。
        import task_guard as _tg9
        import claim_pipeline as _cp9
        import repair_journal as _rj9
        _keep_sp = _tg9.STATE_PATH
        _keep_store = _rj9.STORE
        _ok_slug = ""
        # ★先頭40件に貼り付けない★（2026-09-11・Codexの指摘）＝
        #   41件目以降に書ける機種があっても落ちる／先頭が全部READYでも落ちる。
        for _cand in sorted(os.listdir(_keep)):
            if not _cand.endswith(".json"):
                continue
            _cs = _cand[:-5]
            try:
                if _cp9.assess(_cs)["stage"] in _tg9.WRITABLE_STAGES:
                    _ok_slug = _cs
                    break
            except Exception:                                # noqa: BLE001
                continue
        t("　（前提）書いてよい段階の機種が実在する"
          "（★無いとこの対照は何も試していない★）", bool(_ok_slug))
        if _ok_slug:
            # ★★合意（AGREED）まで通す★★（2026-09-11・Codexの指摘P2⑤）
            #   ★直す前は decision_finding が無いまま「通った」★ので、
            #   ★合意なしでも書ける状態を“成功例”として固定していた★。
            import hashlib as _hl9
            _store9 = os.path.join(td, "repairs")
            os.makedirs(_store9, exist_ok=True)
            _rj9.STORE = _store9
            _fid9 = "0" * 16
            _dp9 = os.path.join(_keep, _ok_slug + ".json")
            _sha9 = _hl9.sha256(
                io.open(_dp9, "rb").read().replace(b"\r\n", b"\n")).hexdigest()
            io.open(os.path.join(_store9, _fid9 + ".json"), "w",
                    encoding="utf-8").write(json.dumps(
                        {"schema_version": _rj9.SCHEMA, "finding_id": _fid9,
                         "slug": _ok_slug, "state": "AGREED",
                         "source_sha256": _sha9, "history": []},
                        ensure_ascii=False))
            _sp9 = os.path.join(td, "guard_state.json")
            io.open(_sp9, "w", encoding="utf-8").write(json.dumps(
                {"schema": 1,
                 "tasks": {"update-machine": {
                     "run_date": _tg9._today(),
                     "target_slug": _ok_slug, "guard_slug": _ok_slug,
                     "mutation_started": False,
                     "decision_finding": _fid9,
                     "codex_rounds": 0, "final_stage": None}},
                 "day": {}, "reservations": {}, "repair": {},
                 "night": {}, "manual_commits": []}, ensure_ascii=False))
            _tg9.STATE_PATH = _sp9
            try:
                _gp9 = _guard_problem(_ok_slug)
                # ★（対照）合意の印が無ければ通さない★
                io.open(_sp9, "w", encoding="utf-8").write(json.dumps(
                    {"schema": 1,
                     "tasks": {"update-machine": {
                         "run_date": _tg9._today(),
                         "target_slug": _ok_slug, "guard_slug": _ok_slug,
                         "mutation_started": False,
                         "codex_rounds": 0, "final_stage": None}},
                     "day": {}, "reservations": {}, "repair": {},
                     "night": {}, "manual_commits": []}, ensure_ascii=False))
                _gp9b = _guard_problem(_ok_slug)
                # ★（対照）前日の記録は担当と見なさない★
                io.open(_sp9, "w", encoding="utf-8").write(json.dumps(
                    {"schema": 1,
                     "tasks": {"update-machine": {
                         "run_date": "2000-01-01",
                         "target_slug": _ok_slug, "guard_slug": _ok_slug,
                         "decision_finding": _fid9}},
                     "day": {}, "reservations": {}, "repair": {},
                     "night": {}, "manual_commits": []}, ensure_ascii=False))
                _gp9c = _guard_problem(_ok_slug)
            finally:
                _tg9.STATE_PATH = _keep_sp
                _rj9.STORE = _keep_store
            t("　（対照）合意（AGREED）の印が無ければ通さない"
              "（★--decision なしで担当を取れば合意なしで書けた★）",
              "見つけたもの" in _gp9b)
            t("　（対照）前日の担当記録は、今日の担当と見なさない"
              "（★日付を見ないと、古い記録で毎朝のタスクが止まる★）",
              "担当を取っていません" in _gp9c)
            t("　（対照）担当を取っていれば、関門は通す"
              "（★断るだけの壊れ方なら毎朝のタスクが黙って止まる★）",
              _gp9 == "")
            if _gp9:
                print("   通らなかった理由:", _gp9[:120])

        # ★★担当を取っていなければ、記事を1文字も書き換えられない★★
        #   （2026-09-11・台帳#514／#640）
        #   ★12日間あいていた穴★＝関門は task_guard に在ったのに、
        #   ★書く側が一度も呼んでいなかった★。実際に3回踏んでいる
        #   （2026-08-30に2回・2026-09-11に1回）。
        #   ★すぐ下の r7 が対照★＝同じ決定を関門なしで通すと書ける。
        _keep_g = io.open(p, encoding="utf-8").read()
        _rg = apply_decision(
            dec([{"op": "drop", "text": "B の行です。", "why": "…",
                  "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]),
            apply_it=True)                      # ★関門は既定のまま★
        t("★★担当を取っていなければ、記事を1文字も書き換えられない★★"
          "（★関門は在ったのに、書く側が呼んでいなかった＝3回踏んだ★）",
          _rg.get("wrote") is not True
          and any("担当を取っていません" in str(x)
                  for x in (_rg.get("problems") or [])))
        t("　同時に、記事は1文字も変わっていない",
          io.open(p, encoding="utf-8").read() == _keep_g)

        r7 = apply_decision(dec([{"op": "drop", "text": "B の行です。",
                                  "why": "…", "meaning_why": "2AIで読み比べ、同じ内容だと判断しました"}]), apply_it=True, guard=False)
        t("　通れば書ける", r7.get("wrote") is True)
        with io.open(p, encoding="utf-8") as f:
            t("　消したい行だけが消えている",
              json.load(f)["sections"][0]["body"]
              == ["A の行です。", "C の行です。"])
    finally:
        globals()["DETAILS"] = _keep

    print()
    # ★★段落の一部だけを直せる★★（2026-08-30・台帳#512）
    #   ★2026-08-30に、人気6機種で決めた55件のうち20件が
    #     「段落まるごとしか指定できない」ために入らなかった★
    t("★★変更を含む一文まで広げて検査する★★"
      "（部分文字列は場所の特定にだけ使う）",
      check_range({"sections": [{"body": ["あああ。CZ間320G〜が狙い目です。"
                                          "AT間1200Gも。"]}]},
                  {"before": "CZ間320G", "after": "CZ間330G",
                   "where": "body"})[0]
      == "CZ間320G〜が狙い目です。")
    t("　★隣の文は巻き込まない★（1200Gを検査に入れない）",
      "1200G" not in check_range(
          {"sections": [{"body": ["あああ。CZ間320G〜が狙い目です。"
                                  "AT間1200Gも。"]}]},
          {"before": "CZ間320G", "after": "CZ間330G",
           "where": "body"})[1])
    t("　★指定が一文をまたいだら断る★",
      "またいで" in (check_range(
          {"sections": [{"body": ["あああ。CZ間320Gです。"]}]},
          {"before": "あああ。CZ間320G", "after": "X",
           "where": "body"})[2] or ""))
    t("　★場所の指定が無ければ断る★",
      "where" in (check_range(
          {"sections": [{"body": ["あああ。CZ間320Gです。"]}]},
          {"before": "CZ間320G", "after": "CZ間330G"})[2] or ""))
    t("　★同じ文字が2か所にあれば断る★",
      "決められません" in (check_range(
          {"sections": [{"body": ["CZ間320Gです。", "CZ間320Gでした。"]}]},
          {"before": "CZ間320G", "after": "CZ間330G",
           "where": "body"})[2] or ""))
    t("　★段落まるごとの指定は、いままでどおり★",
      check_range({"sections": [{"body": ["あああ。"]}]},
                  {"before": "あああ。", "after": "いいい。",
                   "where": "body"})[0] == "あああ。")
    t("　★変更が文末で終わるとき、次の文まで広げない★",
      check_range({"sections": [{"body": ["あああ。いいい。ううう。"]}]},
                  {"before": "いいい。", "after": "えええ。",
                   "where": "body"})[0] == "いいい。")
    t("　★記号だけになる直し方は断る★",
      "記号だけ" in (check_range(
          {"sections": [{"body": ["あああ。"]}]},
          {"before": "あああ", "after": "", "where": "body"})[2] or ""))

    # ★★ポチポチくんの数値を材料に渡す★★（2026-09-18・台帳#698）
    #   ★本物の setting.html から読む★＝手作りの材料を採点しない（罠①）。
    #   ★ファンキージャグラー2で実際に起きた★＝記事に2通りのぶどう確率があり、
    #   2AIは「どの出典にも無い」と結論して台帳へ落としたが、
    #   読者が使う値はここに入っていて、本文の片方と一致していた。
    #   ★値の合否は試料で見る★＝本物の機種の中身を使うと、その機種を
    #   直した日に守りを1行も壊していないのに赤くなる（罠㉙）。
    import tempfile as _tf
    #   ★本物と同じ形にする★（2026-09-18・Codexの指摘）＝
    #   試料に `const MACHINE_CONFIGS = {` が無いと、
    #   ★「その名簿の中だけを読む」を一度も試験していない★ことになる。
    #   だから**その外側に、同じ形の偽物**を置いて、拾わないことを見る。
    _FIX = ("<script>\n"
            "// ★名簿の外にある同名の区画★（ここを拾ったら間違い）\n"
            "const OTHER = {\n"
            "  zzz_shiken: {\n    rates: {\n"
            "      grape: {1:1/1.11, 6:1/1.22}\n    }\n  },\n"
            "};\n"
            "const MACHINE_CONFIGS = {\n"
            "  zzz_mae: {\n    rates: {\n"
            "      bell:  {1:1/7.10, 6:1/6.50}\n    }\n  },\n"
            "  zzz_shiken: {\n"
            "    note: 'ぶどうは通常時のみカウント。',\n"
            "    rates: {\n"
            "      big:   {1:1/266.4, 6:1/219.9},\n"
            "      grape: {1:1/5.94,  6:1/5.67}\n    }\n  },\n"
            # ★自分の確率を持たない機種★＝区画で切らないと、
            #   **次の機種の確率をこの機種のものとして渡す**
            "  zzz_karappo: {\n    note: 'この機種は確率を持ちません。',\n  },\n"
            "  zzz_ato: {\n    rates: {\n"
            "      grape: {1:1/9.99, 6:1/9.11}\n    }\n  },\n"
            "};\n"
            "// ★名簿の後ろにも同じ形を置く★（最後の機種が持たない時に拾わないか）\n"
            "const AFTER = { zzz_karappo: { rates: {\n"
            "      grape: {1:1/3.33, 6:1/3.44}\n    } } };\n"
            "</script>\n")
    _fd, _fp1 = _tf.mkstemp(suffix=".html")
    os.close(_fd)
    io.open(_fp1, "w", encoding="utf-8", newline="").write(_FIX)
    try:
        _pg1 = _pochi_rates("zzz_shiken", _fp1)
        t("★★ポチポチくんが使う確率を読める★★"
          "（★これが無いと、サイトが自分で持っている答えに2AIが気づけない★）",
          _pg1.get("grape", {}).get("1") == "1/5.94"
          and _pg1.get("grape", {}).get("6") == "1/5.67")
        t("　★前後の機種の区画へはみ出さない★"
          "（前の機種の bell も、次の機種の grape も混ざらない）",
          set(_pg1) == {"big", "grape", "_note"}
          and _pg1["big"]["6"] == "1/219.9"
          and "9.99" not in json.dumps(_pg1))
        t("　★入っていない機種は空を返す★（Aタイプ以外は入っていない）",
          _pochi_rates("zzz_nai", _fp1) == {})
        # ★★「そもそも無い」と「在るのに読めない」を分ける★★
        #   ★直す前はどちらも空★＝書き方が変わって読めなくなっても、
        #   静かに「渡していない状態」へ戻れた（誰も気づかない）。
        t("★★区画は在るのに読めないときは、そうと分かる★★"
          "（★静かに『渡していない状態』へ戻らない★）",
          _pochi_rates("zzz_karappo", _fp1).get("_unreadable")
          == "zzz_karappo")
        t("　★そもそも無い機種と取り違えない★",
          "_unreadable" not in _pochi_rates("zzz_nai", _fp1))
        # ★★ここが本当に危ない形★★＝自分の確率を持たない機種。
        #   区画で切らないと、**次の機種の確率をこの機種のものとして渡す**
        #   ＝2AIが別の機種の数値を根拠に記事を直してしまう。
        t("★★自分の確率を持たない機種に、次の機種の数値を渡さない★★",
          "9.99" not in json.dumps(_pochi_rates("zzz_karappo", _fp1)))
        # ★★名簿（MACHINE_CONFIGS）の中だけを読む★★（2026-09-18・Codexの指摘）
        #   ★直す前★＝ファイル全体から最初の区画を探していたので、
        #   同じ名前の区画が前にあればそちらを読んだ。
        t("★★名簿の外にある同名の区画を読まない★★"
          "（★前に置かれた別のJSの数値を、この機種のものとして渡さない★）",
          "1.11" not in json.dumps(_pg1))
        t("★★名簿の後ろにある同名の区画も読まない★★"
          "（★最後の機種が確率を持たないとき、その先を拾わない★）",
          "3.33" not in json.dumps(_pochi_rates("zzz_karappo", _fp1)))
        t("　★新しい数字を作らない★（分数は文字のまま）",
          all(isinstance(v, str) and v.startswith("1/")
              for v in _pg1.get("grape", {}).values()))
    finally:
        os.unlink(_fp1)
    # ★★表のセルを直せること★★（2026-09-18・台帳#698）
    #   ★直す前は本文・注記・基本情報表・要約ボックス・リード文だけ★＝
    #   **表のセルにある事実は、更新タスクから一切直せなかった**
    #   （実測＝86記事・1,724セル）。基本スペックを表へ移した機種ほど
    #   直せない、という状態だった。
    _CELLD = {"name": "試験機",
              "sections": [{"title": "基本スペック", "type": "table",
                            "tables": [{"headers": ["項目", "値"],
                                        "rows": [["天井", "1200G"],
                                                 ["ぶどう", "1/5.94（未確認1/6.33）"]]}]},
                           {"title": "本文",
                            "body": ["1/5.94（未確認1/6.33）です。",
                                     # ★出どころに使う逐語★＝書き換え後と
                                     #   同じ係り先（1/ のあとで終わる）
                                     "1/5.94"]}]}
    _cw = "sections[0].tables[0].rows[1][1]"
    t("★★表のセルを名指しで直せる★★"
      "（★これが無いと、表へ移した事実は誰も直せない★）",
      cell_target(_cw) == (0, 0, 1, 1))
    t("　★節・表・行・列が全部そろわないと受け取らない★",
      cell_target("sections[0].tables[0].rows[1]") is None
      and cell_target("tables[0].rows[1][1]") is None)
    t("★★同じ文字が本文にもあっても、名指ししたセルだけを直す★★"
      "（★場所を言っているのに『2か所あります』で止まらない★）",
      _plan_kinds(_CELLD, _cw, "1/5.94（未確認1/6.33）", "1/5.94")
      == ["table_cell"])
    t("　★別の節の同じ位置は書き換えない★",
      _plan_kinds(_CELLD, "sections[1].tables[0].rows[1][1]",
                  "1/5.94（未確認1/6.33）", "1/5.94") == [])
    t("　★セルの一部だけも直せる★",
      _plan_kinds(_CELLD, _cw, "（未確認1/6.33）", "") == ["table_cell_in"])
    # ★★設定示唆の札の文字も直せる★★（2026-10-29・朝タスクが「札のセルが道具で直せない」と残していた）
    _BD = {"sections": [{"title": "設定示唆まとめ", "type": "settei", "tables": [{
        "headers": ["ボイス", "示唆"],
        "rows": [["刃牙", {"text": "通常A（基本）", "badge": "hint"}],
                 ["勇次郎", {"text": "設定4以上", "badge": "ok"}]]}]}]}
    _bw = "sections[0].tables[0].rows[0][1]"
    t("★★設定示唆の札の文字を名指しで直せる★★（直す前は文字のセルしか直せなかった）",
      _plan_kinds(_BD, _bw, "通常A（基本）", "デフォルト") == ["table_cell"]
      and _plan_kinds(_BD, _bw, "（基本）", "") == ["table_cell_in"])
    _brow = json.loads(json.dumps(_BD["sections"][0]["tables"][0]["rows"][0]))
    _set_cell(_brow, 1, "デフォルト")
    t("　★書くのは文字だけ・強さの印（badge）は元のまま★",
      _brow[1] == {"text": "デフォルト", "badge": "hint"})
    t("　★知らない形の辞書のセルは直さない★",
      _cell_str({"text": "x", "badge": "ok", "color": "red"}) is None)

    # ★★セルの一部だけを直すときも、文のまとまりまで広げて確かめる★★
    #   （2026-09-18・Codexの指摘）★直す前は候補0件で素通り★＝
    #   検査の単位が「セルの中の文」ではなく、指定した短い文字のままだった。
    #   ＝数値の係り先が**短い断片**で見られ、弱い照合になっていた。
    _rc = {"sections": [{"tables": [
        {"rows": [["x", "通常時は1200G、リセット後は500Gです。"]]}]}]}
    _rb, _ra, _rw = check_range(
        _rc, {"before": "500G", "after": "600G",
              "where": "sections[0].tables[0].rows[0][1]"})
    t("★★セルの一部を直すときは、その文まで広げて確かめる★★"
      "（★広げないと数値の係り先が短い断片で見られる★）",
      _rw is None and _rb == "通常時は1200G、リセット後は500Gです。"
      and _ra == "通常時は1200G、リセット後は600Gです。")

    # ★★通しで書き込むところまで見る★★（2026-09-18・自分で踏んだ）
    #   ★組めるだけでは足りない★＝書き込み側がその種類を知らないと、
    #   **何もせずに次へ進んで「書きました」と報告する**（実際にそうなった）。
    import tempfile as _tf2
    _td2 = _tf2.mkdtemp()
    _keep2 = globals()["DETAILS"]
    globals()["DETAILS"] = _td2
    try:
        _p2 = os.path.join(_td2, "zzz_cell.json")
        _d2 = json.loads(json.dumps(_CELLD))
        _d2["slug"] = "zzz_cell"
        with io.open(_p2, "w", encoding="utf-8", newline="\n") as _f2:
            json.dump(_d2, _f2, ensure_ascii=False, indent=1)
            _f2.write("\n")
        import hashlib as _h2
        _sha2 = _h2.sha256(io.open(_p2, encoding="utf-8").read()
                           .encode("utf-8").replace(bytes([13, 10]),
                                                    bytes([10]))).hexdigest()
        _q2 = os.path.join(_td2, "dec.json")
        io.open(_q2, "w", encoding="utf-8").write(json.dumps({
            "schema_version": SCHEMA, "slug": "zzz_cell",
            "source_sha256": _sha2, "decided_by": ["claude", "codex"],
            "actions": [{"op": "replace", "where": _cw,
                         "why": "裏付けの無い値を落とす",
                         "meaning_why": "残す数値は変えていない（試験）",
                         "before": "1/5.94（未確認1/6.33）",
                         "after": "1/5.94",
                         "numbers_from": "1/5.94"}],
            "numbers_removed": [{"n": "6.33", "why": "裏付けを確認できないため"}],
        }, ensure_ascii=False))
        _r2 = apply_decision(_q2, True, guard=False)
        _after2 = json.loads(io.open(_p2, encoding="utf-8").read())
        t("★★組んだだけでなく、セルが本当に書き換わる★★"
          "（★書き込み側が種類を知らないと、黙って飛ばして"
          "「書きました」と報告する★）",
          _r2.get("wrote")
          and _after2["sections"][0]["tables"][0]["rows"][1][1] == "1/5.94")
        t("　★指していない行は1文字も動かない★",
          _after2["sections"][0]["tables"][0]["rows"][0] == ["天井", "1200G"]
          and _after2["sections"][1]["body"][0] == "1/5.94（未確認1/6.33）です。")

        # ★★行が増える操作と組み合わせても、別のセルへ書かない★★
        #   （2026-09-18・Codexの指摘）★場所は「変更前の記事」から組む★のに
        #   書き込みは順番に当てるので、先に行が増えると後ろの行がずれる。
        #   ＝★狙ったセルの1つ手前（別のセル）へ書いてしまう★。
        _p3 = os.path.join(_td2, "zzz_cell2.json")
        _d3 = json.loads(json.dumps(_CELLD))
        _d3["slug"] = "zzz_cell2"
        # ★分けられる形の行にする★＝分けたセルを区切りでつなぐと元に戻ること
        _d3["sections"][0]["tables"][0]["rows"][0] = ["天井 天井2",
                                                     "1200G 1300G"]
        with io.open(_p3, "w", encoding="utf-8", newline="\n") as _f3:
            json.dump(_d3, _f3, ensure_ascii=False, indent=1)
            _f3.write("\n")
        _sha3 = _h2.sha256(io.open(_p3, encoding="utf-8").read()
                           .encode("utf-8").replace(bytes([13, 10]),
                                                    bytes([10]))).hexdigest()
        _q3 = os.path.join(_td2, "dec3.json")
        io.open(_q3, "w", encoding="utf-8").write(json.dumps({
            "schema_version": SCHEMA, "slug": "zzz_cell2",
            "source_sha256": _sha3, "decided_by": ["claude", "codex"],
            "actions": [
                {"op": "split_row", "where": "sections[0].tables[0].rows[0]",
                 "why": "潰れた行を分ける（試験）", "sep": " ",
                 "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました",
                 "before": ["天井 天井2", "1200G 1300G"],
                 "after": [["天井", "1200G"], ["天井2", "1300G"]]},
                {"op": "replace", "where": _cw,
                 "why": "裏付けの無い値を落とす（試験）",
                 "meaning_why": "残す数値は変えていない（試験）",
                 "before": "1/5.94（未確認1/6.33）", "after": "1/5.94",
                 "numbers_from": "1/5.94"},
            ],
            "numbers_removed": [{"n": "6.33", "why": "裏付けを確認できないため"}],
        }, ensure_ascii=False))
        _r3 = apply_decision(_q3, True, guard=False)
        _a3 = json.loads(io.open(_p3, encoding="utf-8").read())
        _rows3 = _a3["sections"][0]["tables"][0]["rows"]
        t("★★行が増える操作と一緒でも、別のセルへ書かない★★"
          "（★組んだときの中身と違えば1文字も書かない★）",
          not _r3.get("wrote")
          and _rows3 == [["天井 天井2", "1200G 1300G"],
                         ["ぶどう", "1/5.94（未確認1/6.33）"]])
        t("　★止めた理由が分かる★",
          any("一緒にはできません" in str(x)
              for x in (_r3.get("problems") or [])))
        # ★★移った先がたまたま同じ文字でも止まる★★
        #   （2026-09-18・Codexの指摘）★書く直前の照合だけでは足りない★＝
        #   ずれた先のセルが同じ文字なら照合を通り、
        #   ★挿入された別のセルを書き換える★。だから組合せ自体を断る。
        _p4 = os.path.join(_td2, "zzz_cell3.json")
        _d4 = {"name": "試験機", "slug": "zzz_cell3", "sections": [
            {"title": "基本スペック", "type": "table",
             "tables": [{"headers": ["項目", "値"],
                         "rows": [["前 後", "別値 対象値"],
                                  ["ぶどう", "対象値"]]}]}]}
        with io.open(_p4, "w", encoding="utf-8", newline="\n") as _f4:
            json.dump(_d4, _f4, ensure_ascii=False, indent=1)
            _f4.write("\n")
        _sha4 = _h2.sha256(io.open(_p4, encoding="utf-8").read()
                           .encode("utf-8").replace(bytes([13, 10]),
                                                    bytes([10]))).hexdigest()
        _q4 = os.path.join(_td2, "dec4.json")
        io.open(_q4, "w", encoding="utf-8").write(json.dumps({
            "schema_version": SCHEMA, "slug": "zzz_cell3",
            "source_sha256": _sha4, "decided_by": ["claude", "codex"],
            "actions": [
                {"op": "split_row", "where": "sections[0].tables[0].rows[0]",
                 "why": "潰れた行を分ける（試験）", "sep": " ",
                 "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました",
                 "before": ["前 後", "別値 対象値"],
                 "after": [["前", "別値"], ["後", "対象値"]]},
                {"op": "replace", "where": "sections[0].tables[0].rows[1][1]",
                 "why": "対象値を直す（試験）",
                 "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました",
                 "before": "対象値", "after": "対象値2"},
            ],
        }, ensure_ascii=False))
        _r4 = apply_decision(_q4, True, guard=False)
        _a4 = json.loads(io.open(_p4, encoding="utf-8").read())
        t("★★移った先がたまたま同じ文字でも、別のセルへ書かない★★"
          "（★書く直前の照合だけでは通ってしまう★）",
          not _r4.get("wrote")
          and _a4["sections"][0]["tables"][0]["rows"]
          == [["前 後", "別値 対象値"], ["ぶどう", "対象値"]])
        t("　★見るだけのときも同じ答えになる★"
          "（書く時だけ落ちる、にしない）",
          not apply_decision(_q4, False, guard=False).get("done"))

        # ★★同じ表を2回分けるのも同じ型★★（2026-09-18・Codexの6回目）
        #   1回目が行を増やすと2回目の行番号がずれ、ずれた先が同じ文字なら
        #   ★挿入された行のほうを分けてしまう★（本来の行は残る）。
        def _dec5(actions, rows):
            _pp = os.path.join(_td2, "zzz_c5.json")
            io.open(_pp, "w", encoding="utf-8", newline="\n").write(
                json.dumps({"name": "試験機", "slug": "zzz_c5", "sections": [
                    {"title": "基本スペック", "type": "table",
                     "tables": [{"headers": ["値"], "rows": rows}]}]},
                    ensure_ascii=False, indent=1) + "\n")
            _ss = _h2.sha256(io.open(_pp, encoding="utf-8").read()
                             .encode("utf-8")
                             .replace(bytes([13, 10]), bytes([10]))).hexdigest()
            _qq = os.path.join(_td2, "dec5.json")
            io.open(_qq, "w", encoding="utf-8").write(json.dumps({
                "schema_version": SCHEMA, "slug": "zzz_c5",
                "source_sha256": _ss, "decided_by": ["claude", "codex"],
                "actions": actions}, ensure_ascii=False))
            return _pp, _qq

        _ROWS5 = [["前 対象 行"], ["対象 行"]]
        _p5, _q5 = _dec5([
            {"op": "split_row", "where": "sections[0].tables[0].rows[0]",
             "why": "1件目（試験）", "sep": " ",
             "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました",
             "before": ["前 対象 行"], "after": [["前"], ["対象 行"]]},
            {"op": "split_row", "where": "sections[0].tables[0].rows[1]",
             "why": "2件目（試験）", "sep": " ",
             "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました",
             "before": ["対象 行"], "after": [["対象"], ["行"]]},
        ], _ROWS5)
        _r5 = apply_decision(_q5, True, guard=False)
        t("★★同じ表を2回は分けない★★"
          "（★1回目で行がずれ、挿入された行のほうを分けてしまう★）",
          not _r5.get("wrote")
          and json.loads(io.open(_p5, encoding="utf-8").read())
          ["sections"][0]["tables"][0]["rows"] == _ROWS5)

        # ★★同じセルを2回直すのも断る★★（同上）
        #   ★計画はどちらも「変更前の記事」から組まれる★ので両方通り、
        #   書くときに2件目が止まる＝見るだけでは成功、書くと失敗になる。
        _p6, _q6 = _dec5([
            {"op": "replace", "where": "sections[0].tables[0].rows[0][0]",
             "why": "1件目（試験）",
             "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました",
             "before": "前 対象 行", "after": "前 対象"},
            {"op": "replace", "where": "sections[0].tables[0].rows[0][0]",
             "why": "2件目（試験）",
             "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました",
             "before": "前 対象 行", "after": "前"},
        ], _ROWS5)
        _r6 = apply_decision(_q6, True, guard=False)
        t("★★同じセルを2回は直さない★★"
          "（★見るだけでは成功、書くと失敗、という食い違いを作らない★）",
          not _r6.get("wrote")
          and json.loads(io.open(_p6, encoding="utf-8").read())
          ["sections"][0]["tables"][0]["rows"] == _ROWS5)
        t("　★見るだけでも同じ答え★",
          not apply_decision(_q6, False, guard=False).get("done")
          and not apply_decision(_q5, False, guard=False).get("done"))

        # ★★セルだけの問題ではない★★（2026-09-18・自分で確かめた）
        #   同じ本文の行に2件並べると、★黙って2件目だけが効く★のに
        #   「2件やりました」と報告していた（実測）。場所の種類を問わず断る。
        _p7 = os.path.join(_td2, "zzz_dup.json")
        io.open(_p7, "w", encoding="utf-8", newline="\n").write(json.dumps(
            {"name": "試験機", "slug": "zzz_dup", "sections": [
                {"title": "ヤメ時の判断", "body": ["前 対象 行です。"]}]},
            ensure_ascii=False, indent=1) + "\n")
        _sha7 = _h2.sha256(io.open(_p7, encoding="utf-8").read()
                           .encode("utf-8").replace(bytes([13, 10]),
                                                    bytes([10]))).hexdigest()
        _q7 = os.path.join(_td2, "dec7.json")
        io.open(_q7, "w", encoding="utf-8").write(json.dumps({
            "schema_version": SCHEMA, "slug": "zzz_dup",
            "source_sha256": _sha7, "decided_by": ["claude", "codex"],
            "actions": [
                {"op": "replace", "where": "body", "why": "1件目（試験）",
                 "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました",
                 "before": "前 対象 行です。", "after": "前 対象です。"},
                {"op": "replace", "where": "body", "why": "2件目（試験）",
                 "meaning_why": "2AIで読み比べ、意味は変わらないと判断しました",
                 "before": "前 対象 行です。", "after": "前です。"},
            ]}, ensure_ascii=False))
        _r7 = apply_decision(_q7, True, guard=False)
        t("★★同じ本文の行も2回は直さない★★"
          "（★黙って2件目だけが効くのに「2件やりました」と報告していた★）",
          not _r7.get("wrote")
          and json.loads(io.open(_p7, encoding="utf-8").read())
          ["sections"][0]["body"] == ["前 対象 行です。"])

        # ★★消す操作も同じ★★（2026-09-18・Codexの7回目／自分で再現した）
        #   ★直す前は消す操作を検査から外していた★＝
        #   同じ行を2回消す決定は、計画に2件入るのに削除は集合で1件に畳まれ、
        #   ★「2件やりました」と報告して1件しか効かない★（実測）。
        #   ★種類でまとめると交差が漏れる★ので、本文は物理の場所でまとめる。
        _BODY8 = ["消す行です。", "残る行です。", "もう1行あります。"]

        def _dec8(actions):
            _pp = os.path.join(_td2, "zzz_dl.json")
            io.open(_pp, "w", encoding="utf-8", newline="\n").write(
                json.dumps({"name": "試験機", "slug": "zzz_dl", "sections": [
                    {"title": "ヤメ時の判断", "body": list(_BODY8)}]},
                    ensure_ascii=False, indent=1) + "\n")
            _ss = _h2.sha256(io.open(_pp, encoding="utf-8").read()
                             .encode("utf-8")
                             .replace(bytes([13, 10]), bytes([10]))).hexdigest()
            _qq = os.path.join(_td2, "dec8.json")
            io.open(_qq, "w", encoding="utf-8").write(json.dumps({
                "schema_version": SCHEMA, "slug": "zzz_dl",
                "source_sha256": _ss, "decided_by": ["claude", "codex"],
                "actions": actions}, ensure_ascii=False))
            return _pp, _qq

        _WHY8 = "2AIで読み比べ、同じ内容だと判断しました"
        _p8, _q8 = _dec8([
            {"op": "drop_line", "text": "消す行です。", "why": "1件目（試験）",
             "meaning_why": _WHY8},
            {"op": "drop_line", "text": "消す行です。", "why": "2件目（試験）",
             "meaning_why": _WHY8},
        ])
        _r8 = apply_decision(_q8, True, guard=False)
        t("★★同じ行を2回消す決定も断る★★"
          "（★削除は集合に畳まれるので、2件と報告して1件しか効かない★）",
          not _r8.get("wrote")
          and not apply_decision(_q8, False, guard=False).get("done")
          and json.loads(io.open(_p8, encoding="utf-8").read())
          ["sections"][0]["body"] == _BODY8)
        _p9, _q9 = _dec8([
            {"op": "replace", "where": "body", "before": "消す行です。",
             "after": "消す行。", "why": "1件目（試験）", "meaning_why": _WHY8},
            {"op": "drop_line", "text": "消す行です。", "why": "2件目（試験）",
             "meaning_why": _WHY8},
        ])
        _r9 = apply_decision(_q9, True, guard=False)
        t("★★直す×消す の交差も断る★★"
          "（★種類でまとめると別の種類なので気づけない★）",
          not _r9.get("wrote")
          and json.loads(io.open(_p9, encoding="utf-8").read())
          ["sections"][0]["body"] == _BODY8)
        # ★★対照＝「同じ文が別の行」にあるときは妨げない★★
        #   （2026-09-18・Codexの8回目で「別の文になっている」と指摘された）
        #   ★`drop_line` は毎回いちばん最初の一致行を選ぶ★ので対照に使えない。
        #   `drop` は使っていない行を順に選ぶので、同じ文でも別の行を指す。
        _SAME = ["同じ文です。", "同じ文です。", "同じ文です。"]
        _p10 = os.path.join(_td2, "zzz_same.json")

        def _dec10():
            io.open(_p10, "w", encoding="utf-8", newline="\n").write(
                json.dumps({"name": "試験機", "slug": "zzz_same", "sections": [
                    {"title": "ヤメ時の判断", "body": list(_SAME)}]},
                    ensure_ascii=False, indent=1) + "\n")
            _ss = _h2.sha256(io.open(_p10, encoding="utf-8").read()
                             .encode("utf-8")
                             .replace(bytes([13, 10]), bytes([10]))).hexdigest()
            _qq = os.path.join(_td2, "dec10.json")
            io.open(_qq, "w", encoding="utf-8").write(json.dumps({
                "schema_version": SCHEMA, "slug": "zzz_same",
                "source_sha256": _ss, "decided_by": ["claude", "codex"],
                "actions": [
                    {"op": "drop", "text": "同じ文です。", "why": "その1（試験）",
                     "meaning_why": _WHY8},
                    {"op": "drop", "text": "同じ文です。", "why": "その2（試験）",
                     "meaning_why": _WHY8},
                ]}, ensure_ascii=False))
            return _qq

        t("　★対照★＝同じ文が別の行にあるときは妨げない（見るだけ）",
          len(apply_decision(_dec10(), False,
                             guard=False).get("done") or []) == 2)
        _r10 = apply_decision(_dec10(), True, guard=False)
        t("　★対照★＝書いても2行だけ消えて1行残る"
          "（★場所が違うものまで断っていないことの証拠★）",
          _r10.get("wrote")
          and json.loads(io.open(_p10, encoding="utf-8").read())
          ["sections"][0]["body"] == ["同じ文です。"])
        # ★★節を丸ごと消す・表の行を消す★★（2026-10-25）
        _DOC_W = {"name": "試験機", "slug": "zzz_whole",
                  "factTable": [["機械割", "97.7%"], ["スルー天井", "0回400G"], ["確認場所", "液晶"]],
                  "sections": [
                      {"title": "天井・恩恵", "body": ["天井：CZ間750G"]},
                      {"title": "基本スペック", "type": "table", "tables": [{"headers": ["項目", "内容"], "rows": [
                          ["天井", "CZ間750G"], ["スルー天井", "0回400G→1回200G"], ["設定段階", "6段階"]]}]},
                      {"title": "違いの節", "body": ["スルー回数で1回200Gまで浅くなります。", "回数で見ます。"]}]}
        _pw = os.path.join(_td2, "zzz_whole.json")

        def _decw(actions, nr=None):
            io.open(_pw, "w", encoding="utf-8", newline="\n").write(
                json.dumps(_DOC_W, ensure_ascii=False, indent=1) + "\n")
            _ss = _h2.sha256(io.open(_pw, encoding="utf-8").read().encode("utf-8")
                             .replace(bytes([13, 10]), bytes([10]))).hexdigest()
            _qq = os.path.join(_td2, "decw.json")
            io.open(_qq, "w", encoding="utf-8").write(json.dumps({
                "schema_version": SCHEMA, "slug": "zzz_whole", "source_sha256": _ss,
                "decided_by": ["claude", "codex"], "numbers_removed": nr or [],
                "actions": actions}, ensure_ascii=False))
            return _qq

        _MWW = "出典に無い仕組みに依存した節なので丸ごと消す（2AI一致）"
        _NRW = [{"n": n, "why": "出典に無いスルー天井の数値（試験）"} for n in ("1回", "200G", "0回", "400G")]
        _AW = [{"op": "drop_section", "text": "違いの節", "why": "試験", "meaning_why": _MWW},
               {"op": "drop_row", "where": "factTable[1]", "text": "0回400G",
                "before": ["スルー天井", "0回400G"], "why": "試験", "meaning_why": _MWW},
               {"op": "drop_row", "where": "sections[1].tables[0].rows[1]", "text": "0回400G→1回200G",
                "before": ["スルー天井", "0回400G→1回200G"], "why": "試験", "meaning_why": _MWW}]
        _rw = apply_decision(_decw(_AW, _NRW), True, guard=False)
        _dw2 = json.loads(io.open(_pw, encoding="utf-8").read())
        t("★★節を丸ごと消す・表の行を消す（基本情報表と節の表）★★",
          _rw.get("wrote") and [x["title"] for x in _dw2["sections"]] == ["天井・恩恵", "基本スペック"]
          and [r[0] for r in _dw2["factTable"]] == ["機械割", "確認場所"]
          and [r[0] for r in _dw2["sections"][1]["tables"][0]["rows"]] == ["天井", "設定段階"])
        t("★消える数値を名指ししなければ断る★（1件ずつの検査）",
          not apply_decision(_decw(_AW, []), True, guard=False).get("wrote"))
        # ★同じ数値がほかの節に残る形★＝最後の数え直しには引っかからないので、
        #   1件ずつの検査だけが止める（罠④＝隣の検査に助けられていないこと）
        _AW5 = [{"op": "drop_section", "text": "違いの節", "why": "試験", "meaning_why": _MWW}]
        _DOC_W["sections"][2]["body"].append("天井はCZ間750Gです。")
        _NR5 = [{"n": n, "why": "出典に無いスルー天井の数値（試験）"} for n in ("1回", "200G")]
        t("★ほかに同じ数値が残っても、消す節の数値は名指しを求める★",
          "名指し" in " ".join(apply_decision(_decw(_AW5, _NR5), False, guard=False)["problems"]))
        _DOC_W["sections"][2]["body"].pop()
        _AW2 = [dict(_AW[1], before=["スルー天井", "0回300G"])]
        t("★場所の行が before と違えば断る★（記事が変わった可能性）",
          "before と違います" in " ".join(apply_decision(_decw(_AW2, _NRW), False, guard=False)["problems"]))
        _AW3 = [_AW[0], {"op": "replace", "where": "body", "before": "回数で見ます。",
                         "after": "回数で確かめます。", "why": "試験", "meaning_why": _MWW}]
        t("★消す節の中を同じ決定で直そうとしたら断る★",
          "消す節の中" in " ".join(apply_decision(_decw(_AW3, _NRW), False, guard=False)["problems"]))
        t("★理由（meaning_why）が無ければ断る★",
          "meaning_why" in " ".join(apply_decision(
              _decw([dict(_AW[0], meaning_why="")], _NRW), False, guard=False)["problems"]))
        _rw4 = apply_decision(_decw([{"op": "drop_section", "text": "無い節", "why": "試験",
                                      "meaning_why": _MWW}], _NRW), True, guard=False)
        t("★見出しが一致しない節は消さない★（1文字も書かない）",
          not _rw4.get("wrote") and json.loads(io.open(_pw, encoding="utf-8").read()) == _DOC_W)
    finally:
        globals()["DETAILS"] = _keep2

    # ★本物では「形」だけ見る★＝どの機種がいくつかは合否にしない
    _real = _pochi_rates("funky_juggler2")
    t("★★本番の setting.html からも読める★★（試料だけで緑にしない）",
      bool(_real.get("grape"))
      and all(str(v).startswith("1/") for v in _real["grape"].values()))
    t("★★gather がそれを本当に渡している★★"
      "（★読むだけの関数を作っても、繋いでいなければ2AIには届かない★）",
      (gather("funky_juggler2").get("counter") or {}).get("grape")
      == _real.get("grape"))

    print(f"{ran[0] - len(ng)}/{ran[0]} " + ("合格" if not ng else "不合格"))
    return 1 if ng else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", nargs="?", choices=("gather", "apply"))
    ap.add_argument("--slug")
    ap.add_argument("--file")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if a.command == "gather":
        if not a.slug:
            ap.error("--slug が要ります")
        # ★表せない字だけ置き換えて、落ちないようにする★（2026-12-05・Codexの指摘＝表のセルを出すようにしたら、
        #   出力の文字の設定が cp932 のとき「—」で落ちた・4機種で再現）。
        #   ★文字の設定そのものは変えない★（utf-8 にすると PowerShell のパイプで読む側が化ける・Codexの2回目の指摘）
        for _s in (sys.stdout, sys.stderr):
            try:
                _s.reconfigure(errors="replace")
            except (AttributeError, ValueError, OSError):
                pass
        g = gather(a.slug)
        if a.json:
            print(json.dumps(g, ensure_ascii=False, indent=1))
            return 0
        # ★★まず記事の全文を出す★★（2026-08-27・Codexの指摘5）
        #   ★直す前は手がかりの一覧しか出なかった★ので、
        #   `--json` を付けない呼び方だと**読むものが無い**ように見えた。
        #   ★手がかりは網羅ではない★＝全文を読まないと見つからない
        #   食い違いのほうが多い（節をまたぐ重複・体言止め など）。
        art = g.get("article") or {}
        print(f"★{a.slug}（{art.get('name') or ''}）の記事 全文★")
        if art.get("lead"):
            print("【リード文】")
            print("  " + str(art["lead"]))
        if art.get("factTable"):
            print("【基本情報表】")
            for row in art["factTable"]:
                print("  " + " ｜ ".join(str(x) for x in row))
        if art.get("summaryBoxes"):
            print("【要約ボックス】")
            for box in art["summaryBoxes"]:
                print(f"  {box.get('label')} ｜ {box.get('value')}")
        for _si, sec in enumerate(art.get("sections") or []):
            print(f"【{sec.get('title')}】"
                  + (f"（{sec['type']}）" if sec.get("type") else ""))
            for line in sec.get("body") or []:
                print("  " + str(line))
            for note in sec.get("notes") or []:
                print("  （表の注記）" + str(note))
            # ★★表と札も出す★★（2026-12-05＝直す前は全文表示に表のセルも札も出ず、
            #   2AIが「解析待ち」の札や表の数字を読めなかった）。名指し（where）の番号つき
            for _ti, _tb in enumerate(sec.get("tables") or []):
                if _tb.get("label"):
                    print(f"  （表{_ti}の小見出し）{_tb['label']}")
                if _tb.get("headers"):
                    print(f"  （表{_ti}の見出し）" + " ｜ ".join(str(x) for x in _tb["headers"]))
                for _ri, _row in enumerate(_tb.get("rows") or []):
                    print(f"  [sections[{_si}].tables[{_ti}].rows[{_ri}]] "
                          + " ｜ ".join(str(x.get("text") if isinstance(x, dict) else x) for x in _row))
            for _row in sec.get("rows") or []:
                print("  （札） " + " ｜ ".join(str(x.get("text") if isinstance(x, dict) else x) for x in _row))
            for _cd in sec.get("cards") or []:
                _ht = _cd.get("hint")
                if isinstance(_ht, dict):
                    # ★文字と強さの印の形の札は、文字だけを出し、直せないことを添える★（名指しは文字の札だけ）
                    _ht = f"{_ht.get('text')}（強さの印つきの札＝名指しでは直せません）"
                print(f"  [sections[{_si}].rows[{_cd['ri']}]] {_cd.get('trigger')} ｜ {_ht}")
        # ★★ポチポチくんが使う数値★★（読者が実際に設定推測に使う値）
        #   ★記事と食い違っていたら、外部の出典を見なくても分かる食い違い★
        _ct = g.get("counter") or {}
        if _ct:
            print("【ポチポチくんが使う確率】"
                  "★読者が実際に押して使う数値です★")
            for _k, _v in _ct.items():
                if _k == "_note":
                    print("  （注記）" + str(_v))
                    continue
                print(f"  {_k} ｜ "
                      + " / ".join(f"設定{s}={x}" for s, x in
                                   sorted(_v.items(), key=lambda kv: kv[0])))
        print()
        print(f"★機械が気づけた手がかり★ {len(g['candidates'])} 件  "
              f"{g.get('counts')}")
        for c in g["candidates"]:
            print(f"  [{c['kind']}] {c.get('section') or ''}")
            for k in ("a", "b", "before", "after", "drop", "mixed", "word"):
                if c.get(k):
                    print(f"      {k}: {str(c[k])[:88]}")
        if not g["candidates"]:
            print("  （機械が気づけたものはありません。"
                  "★手がかりは網羅ではないので、上の全文を読んで決めてください★）")
        return 0
    if a.command == "apply":
        if not a.file:
            ap.error("--file が要ります")
        try:
            r = apply_decision(a.file, a.apply)
        except ValueError as e:
            print(f"★{e}★")
            return 1
        if r["problems"]:
            print("★書きませんでした★")
            for x in r["problems"]:
                print("  ✗ " + str(x)[:140])
            return 3
        print(("★書きました★" if a.apply else "★見るだけ★")
              + f" {len(r['done'])} 件")
        for x in r["done"]:
            print(f"  {x['op']}: {x['why']}")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
