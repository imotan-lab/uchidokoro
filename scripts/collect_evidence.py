#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""collect_evidence.py — 1機種ぶんの「出典の原文」を集める（★判断はしない★）。

★何のための道具か（2026-08-07）★
  これまでは正規表現で値を取り出そうとしていた。しかしサイトごとに書き方が違い、
  「載っているのに読めない」が延々と続いた（実測：6機種に数時間かけて1機種ぶん）。
  ★機械は原文を集めるところまで★にして、**中身の判断はAIがやる**。
  ClaudeとCodexが同じ原文を別々に読み、突き合わせて、違いだけ相談する。
  （2026-08-06に6機種でこの方法に切り替えたら、1往復で全機種の判定が出た）

★この道具がやること／やらないこと★
  やる   : 3つの名鑑から機種ページを見つけ、話題ごとに**関連しそうな抜粋**を集める
           出典のURL・取得日時・本文の指紋・**取りこぼしたか**を必ず添える
  やらない: 値を決める・数字を作る・どれが正しいか選ぶ（★全部AIと人の仕事★）

★これは「原文そのまま」ではない★（2026-08-07・Codex143回目の指摘）
  キーワードの前後だけを切り出すので、**次の文に書かれた条件や例外は落ちる**。
  ClaudeとCodexが同じ欠けた抜粋を読めば、**両方が同じ誤判定をする**。
  だから ①切り捨てたら必ず知らせる（truncated）②切り捨てた話題は自動採用しない
  ③足りなければAIに「この抜粋には無い」と言わせる、の3つで守る。

使い方:
    python scripts/collect_evidence.py --slug yajikita_mairu
    python scripts/collect_evidence.py --slug xxx --topic ceiling
    python scripts/collect_evidence.py --slug xxx --out 依頼文.md
    python scripts/collect_evidence.py --selftest
"""
from __future__ import annotations

import argparse
import inspect
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import safe_json as _sj
import source_lineage as _sl             # noqa: E402
import user_area as _ua                  # noqa: E402
import fetched_page as _fp               # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 話題ごとの「探す言葉」と「その周りをどれだけ取るか」
#   ★広めに取る★＝機械が切り詰めると、判断に要る条件（何を数えるか等）が落ちる。
TOPICS = {
    "ceiling": {"jp": "天井",
                "pat": r"[^。\n]{0,60}天井[^。\n]{0,90}",
                # ★「1,200G」「天井なし」も拾う★（2026-08-07・Codex143回目）
                "need": r"[\d,]{2,6}\s*[GＧ]|\d+\s*スルー|\d+\s*周期"
                        r"|\d+\s*まいる|天井(?:なし|非搭載|無し)"},
    "at": {"jp": "AT/ST/ボーナスの仕様",
           # ★AT・ST・ボーナス単独も拾う★（「ATは30G継続」を落としていた）
           "pat": r"[^。\n]{0,55}(?:純増|1セット|継続率|ループ率|初当り|突入率|上乗せ"
                  r"|AT|ST|ボーナス)[^。\n]{0,85}",
           "need": r"\d"},
    "gameplay": {"jp": "ゲーム性（数字が無い説明も拾う）",
                 "pat": r"[^。\n]{0,55}(?:ゲーム性|突入条件|終了条件|移行|抽選|契機"
                        r"|仕組み|概要)[^。\n]{0,85}",
                 "need": r""},
    "cz": {"jp": "CZ",
           "pat": r"[^。\n]{0,55}(?:CZ|チャレンジ|チャンス(?!アップ))[^。\n]{0,85}",
           "need": r"\d"},
    "reset": {"jp": "朝一・リセット",
              "pat": r"[^。\n]{0,55}(?:設定変更|電源|リセット|朝一|有利区間)"
                     r"[^。\n]{0,85}",
              "need": r""},
    "settei": {"jp": "設定示唆・設定差",
               "pat": r"[^。\n]{0,55}(?:設定[1-6]|設定示唆|高設定|終了画面|トロフィー)"
                      r"[^。\n]{0,85}",
               "need": r""},
    "yame": {"jp": "ヤメ時",
             "pat": r"[^。\n]{0,55}(?:ヤメ|やめ時|やめどき|即ヤメ)[^。\n]{0,85}",
             "need": r""},
}
PER_SOURCE = 12                           # 1出典・1話題あたりの件数の上限
QUOTE_MAX = 400                           # 1件の抜粋の長さの上限（★切ったら言う★）


def _now() -> str:
    import datetime
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def machine(slug: str) -> dict:
    rows = _sj.read_json(os.path.join(BASE, "assets", "data", "machines.json"),
                         expect=(dict, list))
    rows = rows["machines"] if isinstance(rows, dict) else rows
    got = [m for m in rows if m.get("slug") == slug]
    if not got:
        raise SystemExit(f"★そんな機種はありません: {slug}★")
    return got[0]


def quotes(text: str, topic: str, limit: int = PER_SOURCE) -> dict:
    """その話題の抜粋を集める。★取りこぼしたら必ず知らせる★

    戻り値: {"quotes": [...], "matched_total": n, "truncated": bool}
    ★truncated の話題は自動で採用しない★（2026-08-07・Codex143回目。
      13件目に大事な条件があっても、AIには「無い」のと区別が付かない）
    """
    conf = TOPICS[topic]
    need = re.compile(conf["need"]) if conf["need"] else None
    seen, out, total, cut = set(), [], 0, 0
    ends = "".join(("。", chr(10)))
    for m in re.compile(conf["pat"]).finditer(text):
        raw = m.group(0)
        g = " ".join(raw.split())
        if len(g) < 12 or (need and not need.search(g)):
            continue
        # ★重複は「全文が同じ」ときだけ★（2026-08-07・台帳#249）
        #   先頭34字で判定していたので、**書き出しが同じで中身が違う行**
        #   （表の行など）が黙って捨てられ、件数にも出なかった。
        if g in seen:
            continue
        seen.add(g)
        total += 1
        if len(out) < limit:
            # ★文の途中で切れたら必ず言う★（2026-08-07・台帳#249）
            #   切っているのは200字の上限ではなく**キーワードの前後の窓**。
            #   sf6で「バトルパート:15G+」の「+α」が窓の外に出て切れ、
            #   ★ClaudeもCodexも「原文に無い」と判断して気づけなかった★。
            tail_cut = m.end() < len(text) and text[m.end()] not in ends
            head_cut = m.start() > 0 and text[m.start() - 1] not in ends
            if len(g) > QUOTE_MAX:
                g, tail_cut = g[:QUOTE_MAX], True
            if head_cut:
                g = "★前が切れています★…" + g
            if tail_cut:
                g = g + "…★ここで切れています★"
            if head_cut or tail_cut:
                cut += 1
            out.append(g)
    return {"quotes": out, "matched_total": total,
            "truncated": total > len(out),
            "context_truncated": cut}


def _material_verdict(slug: str, url: str, why: str, html: str, page):
    """★本番と同じ渡し方で、控えの答えを引く★（2026-09-17・v4）

    ★渡すもの★（どれか1つでも欠けたら答えない＝fail-closed）
      ・対象のURL
      ・★いま取ってきた本文そのもの★（別取得にしない）

    ★★v4で渡さなくなったもの★★＝証明の型・期待する社・名鑑のメーカー欄・
      DMMの機種名と導入日。どれも「機械が意味を判定する」ための材料で、
      2026-09-17に外した（運営者の指示）。控えの鍵は
      ★機種と対象ページ★で、効く条件は★同じ本文か★と★引用が実在するか★。

    ★例外を握りつぶさない★＝握りつぶしたせいで、置き場所を間違えていたことに
      気づけなかった（2026-08-29・自分で踏んだ）。
      ★同じことがまた起きた★（2026-09-17・Codexの指摘）＝
      消した関数を呼び続けていたのに、例外が握りつぶされて
      **この経路だけ静かに効かなくなっていた**。
      いまは「控えが読めない」だけを握りつぶす。
    """
    # ★★取り込みは握りつぶさない★★（2026-09-17・Codexの指摘2）
    #   ★直す前★＝ここも例外を握りつぶしていたので、
    #   ★消えた・壊れた・読み込みに失敗した★ときに静かに None になり、
    #   「配線が切れたら上へ出す」と書いた説明と実装が食い違っていた。
    import maker_identity_cache as _mic
    try:
        v = _mic.verdict_for(slug, material_url=url, runtime_page=page)
    except _mic.CacheError:
        return None                        # ★控えが読めないなら救わない★
    return (v or {}).get("verdict") if isinstance(v, dict) else v

def collect(slug: str, topics: list, fetch=None, name: str = "") -> dict:
    """1機種ぶん集める。★取れなかった出典も理由つきで残す★

    ★name を渡せる理由（2026-08-09・台帳#273）★
      新台は machines.json にまだ無いので、slug では引けない。
      そのため手順書の2AI工程（新台=STEP 3-B）が**実行できなかった**
      （「そんな機種はありません」で止まる）。正式名称を直接渡せるようにする。
    """
    m = {"slug": slug, "name": name} if name else machine(slug)
    out = {"slug": slug, "name": m.get("name"), "topics": topics, "sources": {}}
    # ★台帳へ届かなかった隔離★（届かないまま静かに出典を失わせない）
    unreported = []
    if fetch is None:
        import ceiling_lookup as _cl
        import directory_index as _di
        import new_machine_watch as _nw

        import machine_sources as _ms

        def _read(where, url, got, publisher=None, html=None,
                  cleaned=False):
            try:
                # ★何のために取りに行くかを名乗る★（2026-08-16・依頼218）
                #   名乗らないと通信の名簿が通さない。ここが集めるのは
                #   記事の材料なので `claim_material`。名乗りを付け忘れて
                #   いたため、2026-08-17は全出典が0件になっていた。
                if html is None:
                    with _nw.fetching("claim_material"):
                        page = _nw._get(url)
                else:
                    page = html
                # ★読んでよい本文にするのは user_area だけ★（台帳#345）
                #   ①名鑑に決まりごとがあれば**箱ごと落とす**（P-WORLDのAI欄）
                #   ②無ければ行単位で切る（従来どおり・依頼175で順番を直した分）
                #   落としきれないときは例外になり、そのページは出典に使わない。
                # ★★掃除は1回だけ★★（2026-08-29・自分で入れた退行）
                #   `fetched_page.fetch` が返すのは**掃除済みの本文**。
                #   もう一度落とそうとすると「箱が見つかりません」になり、
                #   ★全部のページが使えなくなった★（実際にそうなった）。
                got[where] = {"url": url, "publisher": publisher,
                              "text": (_ua.readable_text(page) if cleaned
                                       else _ua.clean_text(page, url))}
            except Exception as e:        # noqa: BLE001
                got[where] = {"url": url, "publisher": publisher,
                              "error": str(e)[:80]}

        def fetch(name):
            got = {}
            cats = _sj.read_json(_di.CATALOGS, expect=dict)["directories"]
            # ★人が一度確かめた出典も足す★（2026-08-07・台帳#265）
            #   名鑑は機種名で引くので、表記が違う機種を引き当てられない。
            #   「スマスロ防振り」↔「痛いのは嫌なので防御力に極振り…」のような
            #   意味の判断はAIがして、確かめた結果をここから読む。
            #   ★控えが無くても止まらない★＝いままで通り名鑑だけで動く。
            try:
                saved = _ms.urls_for(slug)
            except Exception as e:        # noqa: BLE001
                got["_saved_"] = {"error": "控えを読めません: " + str(e)[:60]}
                saved = []
            # ★控えにあるURLは、名鑑側では読まない★（2026-08-10・依頼135のP0-2）
            #   名鑑は一覧のリンク文字だけで見つけたと決めて中身を見ない。
            #   同じURLが先に名鑑として読まれると、控えの同定を通らないまま
            #   本文が入る（ちょんぼりすたは名鑑であり控えの発行者でもある）。
            #   ★末尾の「/」の有無などで別物と見なさない★（依頼136のP0-1）
            #     表記が違うだけで名鑑側が先に読むと、同定を素通りしてしまう。
            saved_urls = {_ms.url_key(r.get("url"))
                          for r in saved if r.get("url")}
            for dir_id, r in (_di.find(name).get("results") or {}).items():
                if r.get("state") != "FOUND":
                    got[dir_id] = {"state": r.get("state")}
                    continue
                if _ms.url_key(r["url"]) in saved_urls:
                    got[dir_id] = {"state": "SAME_AS_SAVED",
                                   "why": "控えと同じページなので控え側で確かめます"}
                    continue
                # ★名鑑で見つけたページも、中身を見て同定する★
                #   （2026-08-11・台帳#309）名鑑は一覧のリンク文字だけで
                #   機種を決めていた。リンク文字が古い機種名のまま中身が
                #   別機種に差し替わると、そのまま材料になっていた。
                pub = (cats.get(dir_id) or {}).get("publisher_id")
                try:
                    # ★★取ってくるのは1回だけ★★（2026-08-29・台帳#498）
                    #   ★控えを確かめる本文と、2AIに見せる本文を同じにする★
                    #   （別々に取ると、同じURLでも中身が変わっていれば食い違う）
                    _fp_page = _fp.fetch(r["url"], "claim_material")
                    page = _fp_page.cleaned_html
                except Exception as e:    # noqa: BLE001
                    got[dir_id] = {"url": r["url"], "publisher": pub,
                                   "error": str(e)[:80]}
                    continue
                ident_ok, ident_why = _ms.directory_page_ok(
                    m.get("name") or "", page)
                # ★★本番が「使う」と決めた控えを、ここでも見る★★
                #   （2026-08-29・台帳#498／実機で食い違いを再現した）
                #   ★直す前は本番より厳しく弾いていた★ので、
                #   ★2AIは本番が使っている材料を見せてもらえなかった★。
                _rescue = _material_verdict(slug, r["url"], ident_why,
                                            page, _fp_page)
                if _rescue == "REJECT_MATERIAL":
                    # ★「使わない」は題で同定できるページにも効かせる★
                    got[dir_id] = {"url": r["url"], "publisher": pub,
                                   "state": "REJECTED_BY_CACHE",
                                   "error": "この機種ではこのページを"
                                            "使わないと決めてあります"}
                    continue
                if not ident_ok and _rescue == "ACCEPT_MATERIAL":
                    ident_ok = True       # ★本番と同じ材料として読む★
                if not ident_ok:
                    # ★捨てない＝2AIが判断できるように材料ごと残す★
                    #   （2026-08-11・運営者の指摘「機械で取れないものは2AIで取る」）
                    #   機械は「題では分からない」と言うだけ。同じ機種かどうかは
                    #   ClaudeとCodexが本文を読んで決め、控えへ登録すれば以後使える。
                    # ★ここも切ってから潰す★（2026-08-13・依頼177のP1）
                    #   通常の経路だけ直していたので、2AIへ渡す抜粋には
                    #   まだ口コミが混ざり得た（改行を先に消すと見出しで切れない）。
                    # ★ここも箱ごと落としてから★（2026-08-14・台帳#345）
                    #   2AIへ渡す抜粋にAIの要約が混ざると、2AIが
                    #   「出典に書いてある」と誤って判断できてしまう。
                    # ★落とせなかったときも、その1件だけを落とす★
                    #   （2026-08-14・依頼196のP1）ここは通常経路の
                    #   _read() の外なので、例外がそのまま外へ出ると
                    #   **他の名鑑まで含めて材料集めが丸ごと止まる**。
                    #   危ないページを使わないことと、処理が止まることは別。
                    try:
                        body = _ua.visible_text(page)
                    except Exception as _e:      # noqa: BLE001
                        got[dir_id] = {"url": r["url"], "publisher": pub,
                                       "error": str(_e)[:120]}
                        continue
                    got[dir_id] = {"url": r["url"], "publisher": pub,
                                   "state": "IDENTITY_UNVERIFIED",
                                   "error": "題ではこの機種のページか分かりません"
                                            f"（{ident_why}）"
                                            "／2AIが本文を読んで判断してください",
                                   "page_title": (_nw.page_title(page) or "")[:90],
                                   # ★判断に要る材料（本文の頭）を付ける★
                                   "excerpt": body[:600]}
                    continue
                _read(dir_id, r["url"], got, pub, html=page, cleaned=True)
            seen_urls = {_ms.url_key(v["url"]) for v in got.values()
                         if v.get("url")}
            for rec in saved:
                url = rec.get("url")
                if not url or _ms.url_key(url) in seen_urls:
                    continue
                seen_urls.add(_ms.url_key(url))
                where = "控え:" + str(rec.get("publisher") or "?")
                # ★★同じ発行者の2ページ目で1ページ目を上書きしない★★（2026-12-20・Codex review429 の4）＝
                #   DMMの機種ページと特集ページ（/specials）を両方控えると、後の方が前の方を消していた
                #   （後が読めないと使える出典が0件になる）。票は発行者で数える（vote_key）ので、名前だけ分ける。
                if where in got:
                    _n = 2
                    while f"{where}#{_n}" in got:
                        _n += 1
                    where = f"{where}#{_n}"
                pub = rec.get("publisher")
                held = _ms.quarantined(rec)
                # ★読む直前に「本当にこの機種のページか」を確かめる★
                #   （2026-08-10・台帳#292）ここが無いと、登録したページが
                #   後日べつの機種へ差し替わっても気づかないまま原文として渡り、
                #   **別機種の天井値**がこの機種の記事の材料になる。
                #   ★隔離中でも確かめだけはする★（2026-08-10・依頼136）
                #     題が1文字変わっただけでも止まるので、確かめないと
                #     一時的な不具合で止まった出典が永久に戻らない。
                try:
                    ck = _ms.recheck(slug, rec)
                except Exception as e:    # noqa: BLE001
                    # ★確かめられないものは使わない★（fail-closed）
                    got[where] = {"url": url, "publisher": pub,
                                  "error": "確かめられません: " + str(e)[:60]}
                    continue
                if ck["state"] != _ms.CHECK_OK:
                    note = ""
                    if ck["state"] == _ms.CHECK_CHANGED:
                        # ★先に隔離を残してから台帳へ送る★（依頼135・回答5）
                        #   ここで控えに残さないと、読む側は毎回止めるのに
                        #   手当ての一覧はずっと「出典あり」と数え続ける。
                        was_sent = bool((rec.get("last_check") or {})
                                        .get("reported"))
                        if not held or not was_sent:
                            # ★毎日は送らない★（初回と、前回届かなかったときだけ）
                            _ms.remember_changed(slug, url, ck, reported=False)
                            sent = _ms.report_changed(slug, rec, ck)
                            _ms.remember_changed(slug, url, ck, reported=sent)
                            if not sent:
                                note = "／★台帳へ届いていません★"
                                unreported.append(url)
                        else:
                            note = "／隔離中（台帳に登録済み）"
                    got[where] = {"url": url, "publisher": pub,
                                  "error": "%s: %s%s"
                                           % (ck["state"], ck["why"], note)}
                    continue
                if held:
                    # ★保存してある手がかりに戻ったので隔離を解く★
                    #   ★解けなかったら本文を使わない★（依頼137のP1-2）
                    #     確かめてからここまでの間に人が --forget や承認をして
                    #     いた場合、こちらは古い控えに対して合格している。
                    rel = _ms.release_quarantine(slug, url,
                                                 rec.get("identity_marks"))
                    if rel.get("state") not in ("RELEASED", "ALREADY_OK"):
                        got[where] = {"url": url, "publisher": pub,
                                      "error": "隔離を解けませんでした（%s）"
                                               % rel.get("state")}
                        continue
                _read(where, url, got, pub, html=ck.get("html"))
            return got
    for dir_id, r in (fetch(m.get("name")) or {}).items():
        if not r.get("text"):
            out["sources"][dir_id] = {k: v for k, v in r.items() if k != "text"}
            continue
        import hashlib
        rec = {"url": r["url"], "publisher": r.get("publisher"),
               # ★同じ原文を2人が読んだことを後から確かめられるように★
               "text_sha256": hashlib.sha256(r["text"].encode("utf-8")).hexdigest(),
               "text_len": len(r["text"]),
               # ★いつの原文か★（同じURLでも中身は日々変わる・台帳#250）
               "fetched_at": _now()}
        for t in topics:
            rec[t] = quotes(r["text"], t)
        out["sources"][dir_id] = rec
    # ★本文が空なら「使える出典」に数えない★（台帳#250）
    #   出典の数で公開の可否を決めるので、ここが緩いと土台が崩れる
    usable = [v for v in out["sources"].values()
              if v.get("url") and not v.get("error")
              and (v.get("text_len") or 0) > 0]
    out["usable_sources"] = len(usable)
    # ★「2つ揃った」を決めるのはページ数ではなく発行者の数★（2026-08-09・依頼125）
    #   名鑑と控えに同じ発行者が出ると、URLが違うだけで2件に見えていた。
    #   例: なな徹1社しか無い機種が「使える出典2件」と表示され、
    #       2AIの突き合わせが「大手2つが一致」と誤って判断できてしまう。
    keys, unknown = set(), []
    for v in usable:
        try:
            keys.add(_sl.vote_key(v.get("publisher")))
        except Exception:                 # noqa: BLE001
            # ★引けないものは票にしない★（仮の名前を作らない）
            unknown.append(v.get("url"))
    # ★共同で作ることがある組は1票にまとめる★（2026-08-14・依頼190のP1）
    keys = _sl.merge_joint(keys)
    out["usable_lineages"] = len(keys)
    out["lineage_unknown"] = unknown
    out["unreported_quarantine"] = unreported
    return out


def as_request(got: dict) -> str:
    """AIへ渡す依頼文にする（★原文とURLだけ・こちらの判断は書かない★）。"""
    L = ["# 判定依頼 — 原文だけを見て中身を決めてください",
         "",
         f"機種: **{got['name']}**（slug: `{got['slug']}`）",
         "",
         "## お願い",
         "- **大手2サイトが合致したものだけ**を採用してください",
         "- **根拠にした引用**と**何出典で一致したか**を必ず書いてください",
         "- ★原文に無い数字を補わないでください★。足りなければ"
         "「この抜粋には無い」と書いてください",
         "- **別物を同じにしない**（例: 通常時とAT間、CZとCZorAT、メインATと上位AT）",
         "- 迷うものは保留にし、**なぜ迷うか**を書いてください",
         ""]
    for dir_id, r in got["sources"].items():
        if not r.get("url"):
            L.append(f"### {dir_id}: 見つかりません（{r.get('state')}）")
            continue
        if r.get("state") == "IDENTITY_UNVERIFIED":
            # ★2AIに判断してもらう★（機械は題では決められなかった）
            L.append(f"### {dir_id}: ★この機種のページか判断してください★")
            L.append(f"{r['url']}")
            L.append(f"- 題: 「{r.get('page_title')}」")
            L.append(f"- 機械の言い分: {r.get('error')}")
            L.append(f"- 本文の頭: 「{(r.get('excerpt') or '')[:400]}」")
            L.append("- **同じ機種なら**、根拠にした逐語を挙げてください"
                     "（控えへ登録すると、次からは機械が確かめます）")
            L.append("- **別の機種なら**、そう書いてください（使いません）")
            L.append("")
            continue
        if r.get("error"):
            L.append(f"### {dir_id}: 取得できません（{r['error']}）")
            continue
        L.append(f"### {dir_id}")
        L.append(f"{r['url']}")
        for t in got["topics"]:
            g = r.get(t) or {}
            qs = g.get("quotes") or []
            mark = ""
            if g.get("truncated"):
                mark = (f"　★抜粋を打ち切りました（全{g.get('matched_total')}件中"
                        f"{len(qs)}件）＝ここは自動で採用しないでください★")
            if g.get("context_truncated"):
                mark += (f"　★{g['context_truncated']}件は途中で切れています"
                         f"（「…★ここで切りました★」の行）＝その先は"
                         f"「原文に無い」ではなく「見えていない」と扱ってください★")
            L.append(f"- ＜{TOPICS[t]['jp']}＞ {len(qs)}件{mark}")
            for q in qs:
                L.append(f"  - 「{q}」")
        L.append("")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ selftest

def _one_bad_page_selftest() -> bool:
    """★1件が落とせなくても、他の名鑑は残るか★（2026-08-14・依頼198のP2）

    未同定ページの経路（2AIへ渡す抜粋を作る側）は、通常の経路の外にある。
    ここで例外が外へ出ると、**他の名鑑まで含めて材料集めが丸ごと止まる**。
    実際にその形を作って、1件だけがエラーになることを確かめる。
    """
    import user_area as _ua2
    bad = "https://ng.test/x"
    good = "https://ok.test/y"

    def _clean(page, url=""):
        if url == bad:
            raise _ua2.UserAreaError("投稿欄を落としきれません（試験）")
        return "天井は999Gです。" * 20

    def fetch(name):
        got = {}
        for dir_id, url in (("dirA", bad), ("dirB", good)):
            try:
                got[dir_id] = {"url": url, "publisher": "chonborista",
                               "text": _clean(None, url)}
            except Exception as e:            # noqa: BLE001
                got[dir_id] = {"url": url, "publisher": "chonborista",
                               "error": str(e)[:120]}
        return got

    r = collect("t_bad", ["ceiling"], fetch=fetch, name="試験機")
    src = r.get("sources") or {}
    return (bool(src.get("dirA", {}).get("error"))
            and not src.get("dirB", {}).get("error")
            and (src.get("dirB", {}).get("text_len") or 0) > 0)


def selftest() -> int:
    """★名鑑一覧は断られる前の形の写しで試す★（2026-11-04・directory_index.catalogs_before_refusal）"""
    import directory_index as _di_cb
    with _di_cb.catalogs_before_refusal():
        return _selftest_body()


def _selftest_body() -> int:
    ok, ran = True, [0]

    def t(name, cond):
        nonlocal ok
        ran[0] += 1
        print(("✅ " if cond else "❌ ") + name)
        ok = ok and bool(cond)

    # ★★1件が落とせなくても、他の名鑑は残る（2026-08-14・依頼198のP2）★★
    #   未同定ページの経路は通常の経路の外にあるので、
    #   そこで例外が外へ出ると材料集めが丸ごと止まる。
    t("★★投稿欄を落とせないページが1件あっても、他の出典は残る★★"
      "／危ないページを使わないことと、処理が止まることは別",
      _one_bad_page_selftest())

    T = ("天井は通常時999G+αで、到達時はボーナスに当選。 "
         "AT純増は約8.0枚/G。 ST「ショウタイム」は10G継続、継続率は約50%。 "
         "CZ「テストチャレンジ」は7G、成功期待度約33%。 "
         "設定変更後は600G+αに短縮。 天井は近いのでヤメ時に注意。")
    def Q(text, topic):
        return quotes(text, topic)["quotes"]

    t("★★天井の抜粋を、値ごと取り出せる★★", any("999G" in q for q in Q(T, "ceiling")))
    t("　数字が無い天井の話は拾わない（見出しなど）", Q("天井・ゾーン・ヤメ時", "ceiling") == [])
    t("★★『1,200G』『天井なし』も拾う★★（2026-08-07・Codex143回目）",
      Q("通常時1,200Gで天井に到達する。", "ceiling")
      and Q("この機種は天井なしの設定狙い専用です。", "ceiling"))
    t("★★ATの仕様も拾える★★",
      any("8.0枚" in q for q in Q(T, "at")) and any("継続率" in q for q in Q(T, "at")))
    t("　『ATは30G継続』のような書き方も拾う（AT単独の語）",
      any("30G" in q for q in Q("メインATは30G継続で消化していきます。", "at")))
    t("　CZも拾える", any("テストチャレンジ" in q for q in Q(T, "cz")))
    t("　リセットも拾える", any("設定変更後" in q for q in Q(T, "reset")))
    t("　ゲーム性（数字が無い説明）も拾う",
      any("突入条件" in q for q in Q("CZの突入条件はレア役成立時となっています。",
                                     "gameplay")))
    _dup = "メインATの純増は約8.0枚/Gです。 メインATの純増は約8.0枚/Gです。"
    t("★★同じ書き出しの重複は1回だけ★★（同じ話が何度も出るページがある）",
      len(Q(_dup, "at")) == 1)
    t("　短すぎる断片は拾わない（見出しの切れ端）", Q("純増8枚", "at") == [])
    _many = "。".join(f"モード{i}の天井は{100+i}Gでボーナスに当選します"
                      for i in range(20)) + "。"
    _g = quotes(_many, "ceiling", limit=5)
    t("★★抜粋を打ち切ったら必ず知らせる★★"
      "（13件目に大事な条件があっても、AIには『無い』のと区別が付かない）",
      _g["truncated"] and _g["matched_total"] == 20 and len(_g["quotes"]) == 5)
    t("　打ち切っていなければ truncated は立たない",
      quotes(T, "ceiling")["truncated"] is False)

    # --- ★黙って切り落とさない★（2026-08-07・台帳#249）
    _long = "あ" * 80 + "天井は1000Gでボーナス当選" + "い" * 120 + "。"
    _lg = quotes(_long, "ceiling")
    t("★★文の途中で切れたら必ず言う★★"
      "（sf6で「15G+」の+αが窓の外に出て切れ、両AIが『原文に無い』と誤判定した）",
      _lg["context_truncated"] == 1
      and "★ここで切れています★" in _lg["quotes"][0]
      and "★前が切れています★" in _lg["quotes"][0])
    t("　文まるごと入っていれば切れたと言わない",
      quotes("天井は1000Gでボーナスに当選する。", "ceiling")["context_truncated"] == 0)
    _same = ("モードAの天井は500Gでボーナスに当選する。"
             "モードAの天井は600Gでボーナスに当選する。")
    _sg = quotes(_same, "ceiling")
    t("★★書き出しが同じでも中身が違えば両方残す★★"
      "（先頭34字で捨てていたので、表の行が黙って消えていた）",
      _sg["matched_total"] == 2 and len(_sg["quotes"]) == 2)
    t("　まったく同じ文は1回だけ",
      quotes("天井は1000Gでボーナス当選。天井は1000Gでボーナス当選。",
             "ceiling")["matched_total"] == 1)

    def _fake(name):
        return {"chonborista": {"url": "https://a.example/1", "text": T},
                "p-world": {"url": "https://b.example/2", "text": T},
                "dmm-ptown": {"state": "HEALTHY_NO_MATCH"}}
    keep = globals()["machine"]
    try:
        globals()["machine"] = lambda slug: {"slug": slug, "name": "試験機"}
        got = collect("t1", ["ceiling", "at"], fetch=_fake)
        t("★★取れなかった出典も理由つきで残す★★（黙って消さない）",
          got["sources"]["dmm-ptown"]["state"] == "HEALTHY_NO_MATCH")
        req = as_request(got)
        t("★★依頼文にURLと原文が入る★★",
          "https://a.example/1" in req and "999G" in req)
        t("★★依頼文にこちらの判断を書かない★★（AIを引っぱらない）",
          "採用" not in req.split("## お願い")[1].split("###")[0]
          .replace("採用してください", ""))
        t("　原文に無い数字を補うなと明記している", "補わないでください" in req)
    finally:
        globals()["machine"] = keep

    # --- ★控えを読む前に同定していることを、つないだ形で確かめる★（台帳#292）
    #   ★関数を足しただけでは効かない★＝実際に呼ばれる道に入っているかを見る。
    import directory_index as _di
    import machine_sources as _ms
    import new_machine_watch as _nw
    keep2 = (_di.find, _ms.urls_for, _ms.recheck, _ms.report_changed, _nw._get,
             _ms.remember_changed, _ms.release_quarantine)
    reported, held, freed = [], [], []

    def _never(url, timeout=20):
        raise AssertionError("★同定を通さずに取りに行きました★")

    try:
        _ms.remember_changed = lambda slug, url, got, reported=False: held.append(
            (url, reported))
        _ms.release_quarantine = lambda slug, url, marks=None: (
            freed.append(url) or {"state": "RELEASED"})
        _di.find = lambda name, catalogs=None: {"results": {}}
        _ms.urls_for = lambda slug, data=None: [
            {"url": "https://a.example/ok", "publisher": "p1"},
            {"url": "https://a.example/ng", "publisher": "p2"},
            # ★隔離中だが、ページは元どおりに戻っている★
            {"url": "https://a.example/ok2", "publisher": "p3",
             "last_check": {"state": _ms.CHECK_CHANGED, "reported": True}},
            # ★隔離中で、まだ直っていない（台帳には登録済み）★
            {"url": "https://a.example/ng2", "publisher": "p4",
             "last_check": {"state": _ms.CHECK_CHANGED, "reported": True}}]
        _ms.recheck = lambda slug, rec, html=None, pubs=None: (
            {"state": _ms.CHECK_OK, "why": "", "html": "<body>" + T + "</body>"}
            if "/ok" in str(rec["url"])
            else {"state": _ms.CHECK_CHANGED, "why": "題が変わりました",
                  "html": None})
        _ms.report_changed = lambda slug, rec, got: reported.append(rec["url"])
        _nw._get = _never
        s = collect("t2", ["ceiling"], name="試験機")["sources"]
        t("★★同定を通った控えだけ原文を渡す★★",
          s["控え:p1"].get("text_len") and not s["控え:p1"].get("error"))
        t("★★題が変わった控えは原文を渡さない★★"
          "（別機種の値がこの機種の材料に混じる経路をふさぐ）",
          s["控え:p2"].get("error") and "text_len" not in s["控え:p2"])
        t("★★変わったことは台帳へ届ける★★（黙って出典を1つ失わない）",
          reported == ["https://a.example/ng"])
        t("★★台帳へ送る前に、先に隔離を控えへ残す★★（依頼135・回答5）"
          "＝送信に失敗しても「使わない」は消えない",
          held and held[0] == ("https://a.example/ng", False))
        t("★★隔離中でも確かめ直し、元どおりなら解除して使う★★（依頼136）"
          "＝確かめないと、一時的な不具合で止まった出典が永久に戻らない",
          freed == ["https://a.example/ok2"]
          and s["控え:p3"].get("text_len"))
        t("　まだ直っていない隔離は使わず、台帳へも送り直さない（毎日は送らない）",
          "text_len" not in s["控え:p4"]
          and "登録済み" in s["控え:p4"]["error"]
          and "https://a.example/ng2" not in reported)
        _ms.release_quarantine = lambda slug, url, marks=None: {
            "state": "MARKS_CHANGED"}
        s2 = collect("t2b", ["ceiling"], name="試験機")["sources"]
        t("★★隔離を解けなかったら本文を使わない★★（依頼137のP1-2）"
          "＝確かめてから解くまでに人が控えを変えていた場合",
          "text_len" not in s2["控え:p3"]
          and "解けませんでした" in s2["控え:p3"]["error"])

        # ★★同じ発行者の控えが2ページあっても、後のページで前のページを消さない★★
        #   （2026-12-20・Codex review429 の4＝DMMの機種ページと特集ページ）
        _ms.release_quarantine = lambda slug, url, marks=None: {"state": "RELEASED"}
        _ms.urls_for = lambda slug, data=None: [
            {"url": "https://a.example/ok", "publisher": "p1"},
            {"url": "https://a.example/ng", "publisher": "p1"}]
        _ms.recheck = lambda slug, rec, html=None, pubs=None: (
            {"state": _ms.CHECK_OK, "why": "", "html": "<body>" + T + "</body>"}
            if "/ok" in str(rec["url"])
            else {"state": _ms.CHECK_CHANGED, "why": "題が変わりました",
                  "html": None})
        s5 = collect("t2c", ["ceiling"], name="試験機")["sources"]
        t("★★同じ発行者の2ページ目が読めなくても、1ページ目の原文は残る★★（上書きしない）",
          s5.get("控え:p1", {}).get("text_len") and not s5["控え:p1"].get("error")
          and s5.get("控え:p1#2", {}).get("error"))

        # ★名鑑が同じURLを先に読んで同定を飛ばす経路★（依頼135のP0-2）
        #   ★末尾の「/」が違うだけの形も同じページとして扱う★（依頼136のP0-1）
        _di.find = lambda name, catalogs=None: {"results": {
            "chonborista": {"state": "FOUND", "url": "https://a.example/x"}}}
        _ms.urls_for = lambda slug, data=None: [
            {"url": "https://www.a.example/x/", "publisher": "chonborista"}]
        seen = []
        _ms.recheck = lambda slug, rec, html=None, pubs=None: (
            seen.append(rec["url"]) or {"state": _ms.CHECK_CHANGED,
                                        "why": "題が変わりました", "html": None})
        s = collect("t3", ["ceiling"], name="試験機")["sources"]
        t("★★控えにあるページは、名鑑側でも同定を飛ばさない★★"
          "（ちょんぼりすたは名鑑であり控えの発行者でもある。"
          "末尾の / や www の違いでも素通りさせない）",
          seen == ["https://www.a.example/x/"]
          and s["chonborista"]["state"] == "SAME_AS_SAVED"
          and s["控え:chonborista"].get("error")
          and "text_len" not in s["控え:chonborista"])
    finally:
        (_di.find, _ms.urls_for, _ms.recheck, _ms.report_changed,
         _nw._get, _ms.remember_changed, _ms.release_quarantine) = keep2

    # ★★本番と2AI用で、使えるページが一致すること★★
    #   （2026-08-29・台帳#498・Codexの設計助言7）
    #   ★繋いだところだけが壊れる型★＝どちらか片方の試験では見つからない。
    #   ★実機で起きたこと★＝本番は「控えでこのページを使うと決めてある」
    #   として材料にしていたのに、2AI用のこの道具は同じページを
    #   IDENTITY_UNVERIFIED で丸ごと外していた。
    #   ＝★2AIは、本番が使っている材料を見せてもらえなかった★。
    _src_mv = inspect.getsource(_material_verdict)
    _src_co = inspect.getsource(collect)
    t("★★2AI用の道具が、本番と同じ控えを見ている★★"
      "／★見ていないと、2AIは本番と違う材料で判断する★",
      "maker_identity_cache" in _src_mv and "runtime_page" in _src_mv)
    # ★★ソースの文字ではなく、本物の控えで通す★★（2026-09-17・Codexの指摘）
    #   ★直す前★＝ここは「ソースにこの関数名があるか」しか見ていなかったので、
    #   ★その関数を消しても緑のまま★で、この経路だけ静かに効かなくなっていた
    #   （例外を握りつぶしていたので実行時にも気づけない）。
    #   ★本物の控えを作って、ACCEPT と REJECT の両方が返ることまで見る★
    import maker_identity_cache as _mic_t
    import user_area as _ua_t
    _MV_URL = "https://chonborista.com/slot/orinpia-slot/264134/"
    _MV_MN = "L転生王女と天才令嬢の魔法革命"
    _MV_HTML = ("<title>【略称】解析情報まとめ 天井</title>"
                '<a class="rating-btn">みんなの評価 (平均0)</a>'
                '<div id="hyouka">星</div>'
                '<ul class="commentlist"><li>投稿</li></ul>'
                f'<div id="entry"><div>機種名 {_MV_MN}</div>'
                "<div>メーカー 京楽</div>"
                "<div>導入日 2026年10月5日</div></div>")

    # ★本物の器で試す★（2026-09-18・台帳#696）＝手書きの偽物を置くと、
    #   指紋の作り方を変えた日に偽物だけ古いまま残り、試験は緑で本番が止まる。
    import fetched_page as _fp_mv

    def _mv_fetch(u):
        import new_machine_watch as _w_t
        _w_t.LAST_FINAL_URL["url"] = u
        return _MV_HTML

    _mv_pg = _fp_mv.FetchedPage(_MV_URL, _MV_URL,
                                _ua_t.clean_html(_MV_HTML, _MV_URL))
    _mv_ev = [{"url": _MV_URL,
               "quote": f"機種名 {_MV_MN} メーカー 京楽 導入日 2026年10月5日",
               "kind": "directory_observation"}]
    _mv_ok = {"ACCEPT_MATERIAL": None, "REJECT_MATERIAL": None}
    for _vd in list(_mv_ok):
        _mv_st = _mic_t._empty()
        try:
            _w_mv = "2AIで別々に本文を読み、同じ結論に達しました（試験用）"
            _mic_t.remember(
                "dmm_5073",
                {"claude": {"verdict": _vd, "why": _w_mv,
                            "body_sha256": _mv_pg.text_sha256},
                 "codex": {"verdict": _vd, "why": _w_mv,
                           "body_sha256": _mv_pg.text_sha256}},
                _mv_ev, "2026-09-17",
                target_url=_MV_URL, store=_mv_st, fetch=_mv_fetch,
                runtime_page=_mv_pg)
        except _mic_t.CacheError:
            _mv_ok[_vd] = "控えを作れませんでした"
            continue
        _keep_load = _mic_t.load
        _mic_t.load = lambda: _mv_st
        try:
            _mv_ok[_vd] = _material_verdict(
                "dmm_5073", _MV_URL, "NAME_CORE_MISMATCH", _MV_HTML, _mv_pg)
        finally:
            _mic_t.load = _keep_load
    t("★★2AI用の道具が、本物の控えの『使う』を受け取る★★"
      "（★ソースの文字を見るだけだと、消えた関数を呼び続けても緑だった★）",
      _mv_ok["ACCEPT_MATERIAL"] == "ACCEPT_MATERIAL")
    t("★★『使わない』も受け取る★★",
      _mv_ok["REJECT_MATERIAL"] == "REJECT_MATERIAL")
    # ★★控えが取り込めないときは、黙って進まず上へ出す★★
    #   （2026-09-17・Codexの指摘2）
    #   ★直す前★＝取り込みの例外も握りつぶしていたので、
    #   モジュールが消えた・壊れた・初期化に失敗した、が
    #   ★静かに「決めていない」になっていた★（配線切れに気づけない）。
    import sys as _sys_mv
    _keep_mod = _sys_mv.modules.get("maker_identity_cache")
    _sys_mv.modules["maker_identity_cache"] = None
    _raised = False
    try:
        _material_verdict("dmm_5073", _MV_URL, "NAME_CORE_MISMATCH",
                          _MV_HTML, _mv_pg)
    except Exception:                      # noqa: BLE001
        _raised = True
    finally:
        if _keep_mod is None:
            _sys_mv.modules.pop("maker_identity_cache", None)
        else:
            _sys_mv.modules["maker_identity_cache"] = _keep_mod
    t("★★控えを取り込めないときは、黙って進まない★★"
      "（★握りつぶすと、この経路だけ静かに効かなくなる★）", _raised)
    t("★★『使わない』と決めた控えは、題で同定できるページにも効く★★",
      "REJECT_MATERIAL" in _src_co)
    t("★★取ってくるのは1回だけ★★"
      "／★別々に取ると、控えを確かめた本文と2AIに見せる本文が食い違う★",
      "_fp.fetch(" in _src_co and "cleaned=True" in _src_co)

    print(f"\n{ran[0]}/{ran[0]} 合格" if ok else "\n不合格あり")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="出典の原文を集める（判断はしない）")
    ap.add_argument("--slug")
    ap.add_argument("--name", default="",
                    help="正式名称（machines.jsonにまだ無い新台のとき）")
    ap.add_argument("--topic", action="append",
                    help=f"既定は全部。選べるもの: {', '.join(TOPICS)}")
    ap.add_argument("--out", help="依頼文の書き出し先（.md）")
    ap.add_argument("--json", help="生データの書き出し先（.json）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.slug:
        # ★★何もしていないのに「成功」を返さない★★（2026-08-22）
        #   ★実際に踏んだ★＝--name だけで呼んだら help を出して終了コード0。
        #   ＝無人タスクからは「その工程は済んだ」に見える。
        #   （今日ずっと追いかけていた「試験が落ちても緑」と同じ形）
        #   ★新台にはまだ machines.json の slug が無い★ので、
        #   DMMの機種IDから作った slug（dmm_<機種ID>）を渡す。
        ap.print_help()
        print()
        print("★--slug が要ります★（新台なら dmm_<機種ID>。--name だけでは動きません）")
        return 2
    topics = a.topic or list(TOPICS)
    for t in topics:
        if t not in TOPICS:
            print(f"★知らない話題です: {t}★（選べるもの: {', '.join(TOPICS)}）")
            return 1
    got = collect(a.slug, topics, name=a.name)
    n = sum(len((v.get(t) or {}).get("quotes") or [])
            for v in got["sources"].values() for t in topics)
    for dir_id, r in got["sources"].items():
        # ★取得できなかったものを「使えた」ように見せない★（Codex143回目）
        if not r.get("url") or r.get("error"):
            print(f"  {dir_id}: 使えません（{r.get('state') or r.get('error')}）")
            continue
        parts = []
        for t in topics:
            g = r.get(t) or {}
            parts.append(f"{TOPICS[t]['jp']}{len(g.get('quotes') or [])}件"
                         + ("★打ち切り★" if g.get("truncated") else ""))
        print(f"  {dir_id}: " + " / ".join(parts))
    # ★「2つ揃ったか」を決めるのは発行者の数★（ページ数ではない・依頼125）
    print(f"使える出典: {got.get('usable_sources')} 件"
          f" ／ ★独立した発行者: {got.get('usable_lineages')} 社★"
          + ("（★1社しかありません＝2つ一致は作れません★）"
             if (got.get('usable_lineages') or 0) < 2 else ""))
    if got.get("lineage_unknown"):
        print("  ※発行者を引けないので票に数えなかったもの: "
              + ", ".join(str(u) for u in got["lineage_unknown"]))
    print(f"合計 {n} 件の原文を集めました")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, indent=1)
        print("生データ:", a.json)
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(as_request(got))
        print("依頼文:", a.out)
    if got.get("unreported_quarantine"):
        # ★止める側に倒す★（2026-08-10・依頼135の回答5）
        #   「別機種に化けた疑い」を見つけたのに台帳へ届いていない。
        #   控えには隔離として残っているので出典が復活することはないが、
        #   人が気づかないまま出典が1つ減った状態が続く。
        print("★別のページに変わった疑いを台帳へ登録できませんでした★: "
              + ", ".join(got["unreported_quarantine"]), file=sys.stderr)
        print("  控えには隔離として残しています。"
              "python scripts/machine_sources.py --recheck --apply "
              "で送り直してください", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except _sj.SafeJsonError as e:
        print(f"★入力データが読めません: {e}★")
        raise SystemExit(1)
