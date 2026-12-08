# -*- coding: utf-8 -*-
"""★モード・ゾーンについて、2AIが決めたことを控える★（2026-09-02・台帳#523の②）

★なぜ `confirmed_values` と別にするか★
  あちらは「値」を控える口で、★出典の逐語引用を必ず求める★。
  ここで決めるのは次の2つで、**片方は引用できない**。

    HAS            … モード・ゾーンがある      → 引用できる
    NONE_CONFIRMED … 無いことを確認できた      → ★引用できない★
                     （存在しないものは引用できない）

  だから「無い」は、引用の代わりに
  ★「全部読めた」という記録（証拠の集合の指紋）★で支える。

★UNKNOWN は控えない★（Codexのレビュー34）＝
  「まだ分からない」は結論ではないので、記録に残さず毎回聞き直す。

★★機械が確かめること★★（意味は判定しない）
  1. 状態が HAS / NONE_CONFIRMED のどちらか
  2. ★証拠の集合が「全部読めた」状態★（欠けた材料で決めさせない）
  3. 判断者が2つ以上（別々の名前）
  4. 理由が書いてある（15字以上）
  5. HAS のときは★引用が1件以上あり、その逐語が本当に本文に在る★
  6. NONE_CONFIRMED でも★書いてある否定文の引用は受け取る★
     （Codexのレビュー35）＝「モードはありません」と**書いてある**なら、
     それは根拠になる。★引用が無くても「無い」は成立する★
     （そのときは独立2出典が根拠）。
  7. ★指紋が変わったら、その控えは使わない★
     （下位ページが1本増えただけで「無い」は覆るため）

★意味の判断は2AIの仕事★＝
  「そのモードは狙い方を変えるのか」「演出だけか」は、ここでは決めない。
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:                                            # noqa: BLE001
    pass

import local_paths as _lp                                    # noqa: E402
import page_corpus as _pc                                     # noqa: E402
import source_lineage as _sl                                  # noqa: E402

STORE = _lp.doc("mode_verdicts.json")
KINDS = ("mode", "zone", "grid")
# ★★grid ＝モードごとの「当たりやすいゲーム数」の表（◎○△）★★（2026-12-08・運営者の要望・Codex review358/359）
#   ★mode・zone とは別の控え★（box_state は mode と zone だけで決める＝grid は表を1つ足すだけ）。
#   親＝同じ機種の mode の控え（HAS）。親の指紋（mode_fp）を控えに残し、親が変われば使わない。
#   ★2AIの一致は「状態」と「表」の両方★＝各AIが先に書いた下書き（draft）から機械が指紋を計算し、全部同じであること。
#   ★行ごとに引用★（その行のゲーム数が引用の中に数として在る＝mode_grid.numbers_in_quote）。
#   ★使ったページの指紋（pages_fp）★を残し、反映の前に取り直して比べる（mode_apply.grid_pages_now）。
#   ★「無い」（NONE_CONFIRMED）は読者に何も出さないので独立2出典を求めない★（使ったページ1件以上と理由は要る）。
GRID_BASIS_KEYS = ("what", "from", "compare")
MIN_BASIS = 6
STATES = ("HAS", "NONE_CONFIRMED")
# ★★判断者の組は confirmed_values.JUDGE_PAIRS★★（2026-09-02・Codexのレビュー35／2026-09-30に1か所へ）
#   ★直す前は「違う文字列が2つ」だけ★だったので、
#   `judges="claude"` を渡すと**1文字ずつ6人**として通った（実際に再現）。
# ★★「無い」と書くには独立2出典★★（2026-09-02・運営者の判断「2サイトだね」）
#   ★「ある」は引用できるので1つでよい★／
#   ★「無い」は引用できないので、1サイトの書き落としを見抜けない★。
MIN_SOURCES_FOR_NONE = 2
MIN_WHY = 15
MIN_QUOTE = 6
SCHEMA = "mode-verdict/v3"


def record_fp(v: dict) -> str:
    """★控えの中身そのものの指紋★（2026-09-02・Codexのレビュー36の重大③）

    ★直す前は「判断者が消えた」「引用が空」しか捕まえられなかった★＝
    ★控えの有効な形を保った改変★（引用を別の文字列に／表のセルを別の内容に）は
    素通りし、★正しい形の誤った表★が公開候補になった。
    """
    import hashlib as _h
    core = {
        "slug": v.get("slug"), "kind": v.get("kind"), "state": v.get("state"),
        "machine_url": v.get("machine_url"), "corpus_fp": v.get("corpus_fp"),
        "decisions": v.get("decisions"), "quotes": v.get("quotes"),
        "table": v.get("table"),
    }
    # ★grid だけ足す★（mode・zone の指紋は前と同じ計算のまま＝控え済みの122機種を無効にしない）
    if v.get("kind") == "grid":
        for k in ("basis", "row_quotes", "pages_fp", "mode_fp"):
            core[k] = v.get(k)
    body = json.dumps(core, ensure_ascii=False, sort_keys=True)
    return "sha256:" + _h.sha256(body.encode("utf-8")).hexdigest()


def _read() -> dict:
    """控えを読む。★「無い」と「読めない」を分ける★（罠の常連）。"""
    if not os.path.isfile(STORE):
        return {}
    with open(STORE, encoding="utf-8") as f:
        got = json.load(f)          # ★壊れていたら例外で止める★
    if not isinstance(got, dict):
        raise ValueError("控えの形が違います（いちばん外側が辞書ではない）")
    return got


def _key(slug: str, kind: str) -> str:
    return f"{slug}::{kind}"


def agreed_state(decisions):
    """★2AIの答えから、機械が一致を導く★（2026-09-02・Codexのレビュー35）

    decisions … [{"judge": "claude", "state": "HAS", "why": "…"}, …]
    返り: (状態, 問題)  … 一致していなければ状態は空

    ★直す前は、呼び出し側が集約済みの答えを渡せた★＝一致は自己申告だった。
    """
    if not isinstance(decisions, (list, tuple)):
        return "", "判断は並びで渡してください（文字列は受け取りません）"
    seen = {}
    for d in decisions:
        if not isinstance(d, dict):
            return "", "判断の1件が辞書ではありません"
        j = str(d.get("judge") or "").strip().lower()
        st = str(d.get("state") or "").strip()
        why = str(d.get("why") or "").strip()
        if not j:
            return "", "判断者の名前が空です"
        if st not in STATES:
            return "", (f"{j} の答えが違います（{st}）"
                        "＝HAS か NONE_CONFIRMED／★UNKNOWN は控えません★")
        if len(why) < MIN_WHY:
            return "", f"{j} の理由が短すぎます（{MIN_WHY}字以上）"
        if j in seen and seen[j] != st:
            return "", f"{j} が2つの違う答えを出しています"
        seen[j] = st
    # ★判断者の組は確定値の控えと同じ決まりを読む★（2026-09-30＝
    #   Codexが利用制限のときの代役も1つの組として認める・同じ規則を2か所に書かない）
    import confirmed_values as _cv
    if _cv.judges_pair(sorted(seen)) is None:
        return "", f"判断者が足りません（要る: {_cv.JUDGES_LABEL}）"
    states = set(seen.values())
    if len(states) != 1:
        # ★一致しなければ結論にしない★（UNKNOWN のまま聞き直す）
        return "", f"2AIの答えが分かれています（{sorted(states)}）"
    return states.pop(), ""


def check(kind: str, machine_url: str, decisions, corpus: dict, pages: dict,
          quotes=None) -> tuple:
    """★控えてよいか★だけを判断する（書き込まない）。

    返り: (状態, 問題)  … 問題が空でなければ控えない。

    ★機種の取り違えを防ぐ★＝証拠束の本体URLを必ず渡させ、
      それが集合に在ることを確かめる（Codexのレビュー35）。
    ★偽の指紋を受け取らない★＝本文から計算し直して突き合わせる。
      ★本文は保存しない★（その場で確かめるだけ）。
    """
    if kind not in KINDS:
        return "", f"種類が違います（{kind}）＝mode か zone"
    if kind == "grid":
        return "", "grid は check_grid で確かめます（表と行ごとの引用が要るため）"
    state, bad = agreed_state(decisions)
    if bad:
        return "", bad
    if not isinstance(corpus, dict) or not corpus.get("complete"):
        return "", ("★証拠の集合が「全部読めた」状態ではありません★"
                    "＝欠けた材料で決めさせない")
    if not isinstance(pages, dict) or not pages:
        return "", "本文が渡されていません（指紋を確かめられません）"

    # ★★偽の指紋を受け取らない★★（2026-09-02・Codexのレビュー35）
    #   ★直す前は {"complete": True, "fp": "x"} だけで「無い」が通った★
    want = _pc.manifest(pages, True, corpus.get("gone"))
    if want["fp"] != corpus.get("fp"):
        return "", "証拠の集合の指紋が、渡された本文と合いません"

    # ★★機種の取り違えを防ぐ★★
    root = _pc._norm(str(machine_url or ""))
    if not root:
        return "", "証拠束の本体URLが渡されていません"
    if root not in set(want["urls"]):
        return "", f"本体URLが証拠の集合にありません（{root[:80]}）"

    for q in (quotes or []):
        if not isinstance(q, dict):
            return "", "引用の1件が辞書ではありません"
        u, text = _pc._norm(str(q.get("url") or "")), str(q.get("quote") or "")
        if len(text.strip()) < MIN_QUOTE:
            return "", f"引用が短すぎます（{MIN_QUOTE}字以上）"
        hit = [k for k in pages if _pc._norm(k) == u]
        if not hit:
            return "", f"引用元が証拠の集合にありません（{u[:80]}）"
        if text not in str(pages.get(hit[0]) or ""):
            return "", f"引用がそのページに在りません（{text[:40]}）"

    if state == "HAS" and not (quotes or []):
        return "", "★「ある」と言うなら、引用が1件以上要ります★"
    if state == "NONE_CONFIRMED":
        # ★★「無い」は引用できないので、独立2出典を求める★★
        #   （2026-09-02・運営者の判断「2サイトだね」）
        #   ★1サイトが書き落としていたら、それを「無い」と読んでしまう★。
        #   ★数えるのは source_lineage.independent() だけ★（監査39）
        n = _sl.independent(_pc.publishers(want["urls"]))
        if n < MIN_SOURCES_FOR_NONE:
            return "", (f"★「無い」と書くには独立した出典が "
                        f"{MIN_SOURCES_FOR_NONE} 件要ります（いま {n} 件）★"
                        "／★引用できないぶん、読み落としを2つ目で確かめる★")
    # ★「無い」に引用は要らないが、あれば受け取る★（Codexのレビュー35）
    #   ＝「モードはありません」と**書いてある**なら、それは根拠になる。
    return state, ""


def record(slug: str, kind: str, machine_url: str, decisions,
           corpus: dict, pages: dict, quotes=None, table=None) -> dict:
    """★機械が確かめてから控える★（1つでも通らなければ書かない）。"""
    if not str(slug or "").strip():
        raise ValueError("機種が空です")
    state, bad = check(kind, machine_url, decisions, corpus, pages, quotes)
    if bad:
        raise ValueError(bad)
    got = _read()
    got[_key(slug, kind)] = {
        "schema": SCHEMA,
        "slug": slug,
        "kind": kind,
        "state": state,
        "machine_url": _pc._norm(str(machine_url)),
        "corpus_fp": corpus.get("fp"),
        "corpus_urls": list(corpus.get("urls") or []),
        "corpus_gone": list(corpus.get("gone") or []),
        # ★各AIの答えをそのまま残す★＝一致は機械が導き直せる
        "decisions": [{"judge": str(d.get("judge")).strip().lower(),
                       "state": str(d.get("state")).strip(),
                       "why": str(d.get("why")).strip()}
                      for d in decisions],
        "quotes": list(quotes or []),
        "table": table or None,
    }
    # ★控え自身の指紋★（保存後の書き換えを見つける）
    got[_key(slug, kind)]["fp"] = record_fp(got[_key(slug, kind)])
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(got, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STORE)
    return got[_key(slug, kind)]


def grid_table_fp(state: str, table) -> str:
    """★2AIが合意した中身の指紋★＝状態と表（HAS のときだけ）。下書きからも最終の控えからも同じ計算で作る。"""
    import hashlib as _h
    body = json.dumps({"state": str(state or ""),
                       "table": table if str(state) == "HAS" else None},
                      ensure_ascii=False, sort_keys=True)
    return "sha256:" + _h.sha256(body.encode("utf-8")).hexdigest()


def grid_agreed(decisions, state: str, table) -> str:
    """★grid の2AIの一致★＝状態だけでなく、表の指紋まで全員が同じであること（Codex review358 の1）。

    decisions … [{"judge","state","why","table_fp"}, …]（table_fp は各AIの下書きから機械が計算したもの）
    返り: 問題（空なら一致）
    """
    st, bad = agreed_state(decisions)
    if bad:
        return bad
    if st != state:
        return "判断から導いた状態と、控える状態が違います"
    want = grid_table_fp(state, table)
    for d in decisions:
        if str(d.get("table_fp") or "") != want:
            return (f"{str(d.get('judge') or '?')} の下書きの表が、控える表と違います"
                    "（★2AIは同じ表に合意していません★）")
    return ""


def _parent(got: dict, slug: str):
    """★親＝同じ機種の mode の控え★（中身が書き換えられていない HAS だけ）。返り: (控え, 問題)"""
    p = got.get(_key(slug, "mode"))
    if not isinstance(p, dict):
        return None, "親（モードの控え）がありません＝先にモードを決めます"
    if p.get("schema") != SCHEMA or p.get("fp") != record_fp(p):
        return None, "親（モードの控え）の中身が確かめられません"
    if p.get("state") != "HAS":
        return None, "親（モードの控え）が「ある」ではありません＝表を作る列がありません"
    tb = p.get("table")
    rows = tb.get("rows") if isinstance(tb, dict) else None
    if not isinstance(rows, list) or not rows:
        return None, "親（モードの控え）に表がありません"
    return p, ""


def parent_names(parent: dict) -> list:
    """親の表の1列目＝モードの名前"""
    tb = parent.get("table") or {}
    return [str(r[0]) for r in (tb.get("rows") or []) if isinstance(r, list) and r]


def check_grid(slug: str, machine_url: str, decisions, corpus: dict, pages: dict,
               state: str, table=None, basis=None, row_quotes=None, used_pages=None,
               store=None) -> tuple:
    """★grid を控えてよいか★（書き込まない）。返り: (問題, 足す項目)

    ★機械が見るのは形と「言うだけでは通らないこと」だけ★＝記号の当否は2AI。
    """
    import mode_grid as _mg
    if state not in STATES:
        return f"状態が違います（{state}）", {}
    bad = grid_agreed(decisions, state, table)
    if bad:
        return bad, {}
    if not isinstance(corpus, dict) or not corpus.get("complete"):
        return "★証拠の集合が「全部読めた」状態ではありません★", {}
    if not isinstance(pages, dict) or not pages:
        return "本文が渡されていません（指紋を確かめられません）", {}
    want = _pc.manifest(pages, True, corpus.get("gone"))
    if want["fp"] != corpus.get("fp"):
        return "証拠の集合の指紋が、渡された本文と合いません", {}
    root = _pc._norm(str(machine_url or ""))
    if not root or root not in set(want["urls"]):
        return "本体URLが証拠の集合にありません", {}
    got = store if store is not None else _read()
    parent, bad = _parent(got, slug)
    if bad:
        return bad, {}
    if parent.get("corpus_fp") != corpus.get("fp"):
        return "親（モードの控え）を決めたときと証拠の集合が違います＝先にモードを決め直します", {}
    # ★使ったページ★＝記号を決めるのに読んだページ全部（Codex review359 の4＝行の数を確かめたページだけでは足りない）
    byurl = {_pc._norm(k): k for k in pages}
    used = [_pc._norm(str(u)) for u in (used_pages or [])]
    if not used:
        return "使ったページ（pages）が1件もありません", {}
    if len(set(used)) != len(used):
        return "使ったページが重複しています", {}
    miss = [u for u in used if u not in byurl]
    if miss:
        return f"使ったページが証拠の集合にありません（{miss[0][:80]}）", {}
    # ★鍵は本文の写しのURLのまま★（取り直すときにそのまま使う＝正規化で末尾の / を落とした形では取れないことがある）
    pages_fp = {byurl[u]: _pc._fp(pages[byurl[u]]) for u in used}
    extra = {"pages_fp": pages_fp, "mode_fp": parent.get("fp"),
             "basis": None, "row_quotes": []}
    if state == "NONE_CONFIRMED":
        if table:
            return "「無い」なのに表があります", {}
        return "", extra
    # ★控えの表は {headers, rows, scope}★（小見出しと凡例は記事にするとき機械が付ける＝Codex review360 の1：
    #   下書きに書かせた表をそのまま控えられるように）
    probs = _mg.core_problems(table, parent_names(parent))
    if probs:
        return "表の形: " + " ／ ".join(probs[:3]), {}
    if not isinstance(basis, dict) or set(basis) != set(GRID_BASIS_KEYS) \
            or any(len(str(basis.get(k) or "").strip()) < MIN_BASIS for k in GRID_BASIS_KEYS):
        return (f"basis（何の当選か what／何を起点に数えるか from／何を比べたか compare）を"
                f"それぞれ{MIN_BASIS}字以上で書いてください"), {}
    rq = row_quotes if isinstance(row_quotes, list) else []
    have = {}
    for q in rq:
        if not isinstance(q, dict) or set(q) != {"row", "url", "quote"}:
            return "行の引用は {row, url, quote} の形です", {}
        u, text, row = _pc._norm(str(q["url"])), str(q["quote"]), str(q["row"])
        if u not in used:
            return f"引用元が使ったページにありません（{u[:80]}）", {}
        if len(text.strip()) < MIN_QUOTE or text not in str(pages.get(byurl[u]) or ""):
            return f"引用がそのページに在りません（{text[:40]}）", {}
        if not _mg.numbers_in_quote(row, text):
            return f"引用の中に、その行のゲーム数がありません（{row}）", {}
        have.setdefault(row, 0)
        have[row] += 1
    rows = [r[0] for r in table["rows"]]
    lack = [r for r in rows if r not in have]
    if lack:
        return f"引用の無い行があります（{lack[:3]}）＝行ごとに1件以上", {}
    extra_rows = [r for r in have if r not in rows]
    if extra_rows:
        return f"表に無い行の引用があります（{extra_rows[:3]}）", {}
    extra["basis"] = {k: str(basis[k]).strip() for k in GRID_BASIS_KEYS}
    extra["row_quotes"] = [{"row": str(q["row"]), "url": _pc._norm(str(q["url"])),
                            "quote": str(q["quote"])} for q in rq]
    return "", extra


def record_grid(slug: str, machine_url: str, decisions, corpus: dict, pages: dict,
                state: str, table=None, basis=None, row_quotes=None, used_pages=None) -> dict:
    """★grid を機械が確かめてから控える★（1つでも通らなければ書かない）。"""
    if not str(slug or "").strip():
        raise ValueError("機種が空です")
    got = _read()
    bad, extra = check_grid(slug, machine_url, decisions, corpus, pages, state, table,
                            basis, row_quotes, used_pages, store=got)
    if bad:
        raise ValueError(bad)
    v = {
        "schema": SCHEMA, "slug": slug, "kind": "grid", "state": state,
        "machine_url": _pc._norm(str(machine_url)),
        "corpus_fp": corpus.get("fp"),
        "corpus_urls": list(corpus.get("urls") or []),
        "corpus_gone": list(corpus.get("gone") or []),
        "decisions": [{"judge": str(d.get("judge")).strip().lower(),
                       "state": str(d.get("state")).strip(),
                       "why": str(d.get("why")).strip(),
                       "table_fp": str(d.get("table_fp"))} for d in decisions],
        "quotes": [],
        "table": table if state == "HAS" else None,
        **extra,
    }
    v["fp"] = record_fp(v)
    got[_key(slug, "grid")] = v
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(got, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STORE)
    return v


def grid_verdict(slug: str, corpus: dict):
    """★いまの証拠に対して grid の控えを使ってよいか★（ページの取り直しはしない＝mode_apply.grid_pages_now）

    返り: (状態, 控え または 理由)  … 使えなければ ("UNKNOWN", 理由)
    ★親（mode）が変わった・使えない → 使わない★（Codex review358 の8）
    """
    import mode_grid as _mg
    st, v = verdict(slug, "grid", corpus)
    if st == "UNKNOWN":
        return st, v
    bad = grid_agreed(v.get("decisions") or [], st, v.get("table"))
    if bad:
        return "UNKNOWN", f"控えの判断が通りません（{bad}）"
    pst, pv = verdict(slug, "mode", corpus)
    if pst != "HAS":
        return "UNKNOWN", f"親（モードの控え）が使えません（{pv if isinstance(pv, str) else pst}）"
    if pv.get("fp") != v.get("mode_fp"):
        return "UNKNOWN", "親（モードの控え）が決め直されました＝表を決め直します"
    if not isinstance(v.get("pages_fp"), dict) or not v["pages_fp"]:
        return "UNKNOWN", "使ったページの記録がありません"
    if st == "HAS":
        probs = _mg.core_problems(v.get("table"), parent_names(pv))
        if probs:
            return "UNKNOWN", "表の形: " + " ／ ".join(probs[:3])
        if not v.get("row_quotes"):
            return "UNKNOWN", "行の引用がありません"
    return st, v


def verdict(slug: str, kind: str, corpus: dict):
    """★いまの証拠に対して、控えを使ってよいか★

    返り: (状態, 控え または 理由)  … 使えなければ ("UNKNOWN", 理由)

    ★★読み直すたびに、控えた内容そのものを検査し直す★★
      （2026-09-02・Codexのレビュー35）＝
      ★直す前は版・状態・指紋しか見ていなかった★ので、
      控えを手で書き換えて判断者や理由を消しても気づけなかった。
    """
    try:
        got = _read()
    except Exception as e:                                   # noqa: BLE001
        return "UNKNOWN", f"控えが読めません（{type(e).__name__}）"
    v = got.get(_key(slug, kind))
    if not isinstance(v, dict):
        return "UNKNOWN", "控えがありません"
    if v.get("schema") != SCHEMA:
        return "UNKNOWN", f"控えの版が違います（{v.get('schema')}）"
    if v.get("slug") != slug or v.get("kind") != kind:
        return "UNKNOWN", "控えの機種・種類が合いません"
    # ★★控えの中身そのものが書き換えられていないか★★
    #   （2026-09-02・Codexのレビュー36の重大③）
    #   ★形を保った改変（引用や表のすり替え）は、これでしか捕まらない★
    if v.get("fp") != record_fp(v):
        return "UNKNOWN", "控えの中身が書き換えられています"
    # ★控えた答えから、いまもう一度一致を導く★（保存後の書き換えを見つける）
    state, bad = agreed_state(v.get("decisions"))
    if bad:
        return "UNKNOWN", f"控えの判断が通りません（{bad}）"
    if state != v.get("state"):
        return "UNKNOWN", "控えの状態と、判断から導いた答えが違います"
    if state == "HAS" and kind != "grid" and not (v.get("quotes") or []):
        return "UNKNOWN", "「ある」なのに引用がありません"      # ★grid は行ごとの引用（row_quotes）を grid_verdict が見る★
    saved = {"complete": True, "fp": v.get("corpus_fp"),
             "urls": v.get("corpus_urls"), "gone": v.get("corpus_gone")}
    if not _pc.same_corpus(saved, corpus or {}):
        return "UNKNOWN", "証拠の集合が変わりました（聞き直しが要ります）"
    return state, v


def box_state(mode_state: str, zone_state: str) -> str:
    """★記事の箱をどうするか★（Codexのレビュー34の集約規則）

      どちらかが HAS            → HAS（表を出す）
      両方 NONE_CONFIRMED       → NONE_CONFIRMED（「ありません」）
      それ以外                  → UNKNOWN（★欄ごと出さない★）

    ★これが無いと★「モードは無いが、狙い方が変わるゾーンはある機種」を
    『モード・ゾーンなし』と誤表示する。
    """
    a, b = str(mode_state or ""), str(zone_state or "")
    if a == "HAS" or b == "HAS":
        return "HAS"
    if a == "NONE_CONFIRMED" and b == "NONE_CONFIRMED":
        return "NONE_CONFIRMED"
    return "UNKNOWN"


def selftest() -> int:
    import tempfile
    global STORE
    keep, STORE = STORE, os.path.join(tempfile.mkdtemp(prefix="mv_"),
                                      "mode_verdicts.json")
    ok, cases = 0, []

    def t(name, cond):
        nonlocal ok
        cases.append(name)
        if cond:
            ok += 1
        print(("✅" if cond else "❌") + " " + name)

    U = "https://nana-press.com/kaiseki/machine/644/"
    S = U + "1/"
    PAGES = {U: "天国モードは次回天井が短縮されます。", S: "ゾーンの話です。"}
    C = _pc.manifest(PAGES, True)
    # ★★2サイト目★★（2026-09-02・運営者の判断「2サイトだね」）
    #   ★「無い」は引用できないので、1サイトの書き落としを見抜けない★
    V = "https://chonborista.com/slot/sammy-slot/12345/"
    PAGES2 = {**PAGES, V: "ちょんぼりすた側の本文です。"}
    C2S = _pc.manifest(PAGES2, True)
    Q = [{"url": U, "quote": "天国モードは次回天井が短縮されます。"}]

    def dec(state, judges=("claude", "codex"),
            why="全ページを読んだうえで判断しました"):
        return [{"judge": j, "state": state, "why": why} for j in judges]

    def refused(reason: str, word: str) -> bool:
        """★断ったことだけでなく、★狙った理由で断ったか★まで見る★

        （2026-09-02・罠㉚／今日この試験自体が罠④を踏んだ）＝
        理由が短いなどの**別の検査**に助けられていないかを確かめる。
        """
        return bool(reason) and word in reason

    try:
        # ── ★Codexが挙げた穴★ ──
        t("★★判断者を文字列で渡しても通さない★★"
          "／★直す前は「claude」を1文字ずつ6人として数えた★",
          refused(agreed_state("claude")[1], "並びで"))
        t("★claude と codex の両方が要る★",
          refused(agreed_state(dec("HAS", ("claude", "gemini")))[1],
                  "足りません"))
        t("★2AIの答えが分かれたら結論にしない★",
          agreed_state([{"judge": "claude", "state": "HAS",
                         "why": "全ページを読んだうえで判断しました"},
                        {"judge": "codex", "state": "NONE_CONFIRMED",
                         "why": "全ページを読んだうえで判断しました"}])[1]
          != "")
        t("★同じAIが違う答えを2つ出したら通さない★",
          agreed_state([{"judge": "claude", "state": "HAS",
                         "why": "全ページを読んだうえで判断しました"},
                        {"judge": "claude", "state": "NONE_CONFIRMED",
                         "why": "全ページを読んだうえで判断しました"},
                        {"judge": "codex", "state": "HAS",
                         "why": "全ページを読んだうえで判断しました"}])[1] != "")
        t("★UNKNOWN は控えない★", agreed_state(dec("UNKNOWN"))[1] != "")
        t("★理由が短ければ通さない★",
          agreed_state(dec("HAS", why="短い"))[1] != "")
        t("　そろっていれば答えを導く", agreed_state(dec("HAS")) == ("HAS", ""))

        t("★★偽の指紋では通さない★★"
          "／★直す前は complete と fp を書くだけで「無い」が通った★",
          refused(check("mode", U, dec("NONE_CONFIRMED"),
                        {"complete": True, "fp": "sha256:x"}, PAGES)[1],
                  "指紋"))
        t("★本文が渡されなければ通さない★",
          refused(check("mode", U, dec("NONE_CONFIRMED"), C, None)[1],
                  "本文"))
        t("★★本体URLが証拠の集合に無ければ通さない★★"
          "／★これが無いと、機種Aの証拠で機種Bを記録できる★",
          refused(check("mode", "https://example.com/x/",
                        dec("NONE_CONFIRMED"), C, PAGES)[1], "本体URL"))
        t("★読めていない証拠では通さない★",
          refused(check("mode", U, dec("HAS"),
                        _pc.manifest(PAGES, False), PAGES, Q)[1],
                  "全部読めた"))
        t("★引用がそのページに無ければ通さない★",
          refused(check("mode", U, dec("HAS"), C, PAGES,
                        [{"url": U, "quote": "書かれていない文です"}])[1],
                  "在りません"))
        t("★引用元が証拠の集合の外なら通さない★",
          check("mode", U, dec("HAS"), C, PAGES,
                [{"url": "https://example.com/", "quote": "あいうえおか"}])[1]
          != "")
        t("★「ある」のに引用が無ければ通さない★",
          refused(check("mode", U, dec("HAS"), C, PAGES, [])[1],
                  "引用が1件以上"))
        t("　短すぎる引用は根拠にしない",
          check("mode", U, dec("HAS"), C, PAGES,
                [{"url": U, "quote": "天国"}])[1] != "")
        t("　種類が違えば通さない",
          check("speed", U, dec("HAS"), C, PAGES, Q)[1] != "")

        # ── 通る側 ──
        t("　「ある」は引用つきで通る",
          check("mode", U, dec("HAS"), C, PAGES, Q) == ("HAS", ""))
        t("★★「無い」は1サイトでは通さない★★"
          "／★引用できないぶん、読み落としを2つ目で確かめる★"
          "（MIN_SOURCES_FOR_NONE を満たすまで断る）",
          refused(check("mode", U, dec("NONE_CONFIRMED"), C, PAGES)[1],
                  "独立した出典"))
        t("　「無い」は2サイトそろえば引用なしで通る",
          check("mode", U, dec("NONE_CONFIRMED"), C2S, PAGES2)
          == ("NONE_CONFIRMED", ""))
        t("★「無い」でも、書いてある否定文は引用として受け取る★（Codexの助言）",
          check("mode", U, dec("NONE_CONFIRMED"), C2S, PAGES2,
                [{"url": S, "quote": "ゾーンの話です。"}])[0]
          == "NONE_CONFIRMED")
        t("★「ある」は1サイトでも通る★（その記述を引用できるから）",
          check("mode", U, dec("HAS"), C, PAGES, Q) == ("HAS", ""))
        t("　同じサイトの下位ページを何本足しても2件にはならない",
          refused(check("mode", U, dec("NONE_CONFIRMED"),
                        _pc.manifest({**PAGES, U + "2/": "あ", U + "3/": "い"},
                                     True),
                        {**PAGES, U + "2/": "あ", U + "3/": "い"})[1],
                  "独立した出典"))

        # ── 控えて、読み直す ──
        record("hokuto", "mode", U, dec("HAS"), C, PAGES, Q,
               table={"rows": [["天国", "…", "…"]]})
        st, v = verdict("hokuto", "mode", C)
        t("　控えたものを読み直せる", st == "HAS" and v["table"] is not None)

        C2 = _pc.manifest({**PAGES, U + "2/": "新しい記事"}, True)
        t("★★下位ページが1本増えたら、控えを使わない★★",
          verdict("hokuto", "mode", C2)[0] == "UNKNOWN")

        # ★★控えを手で書き換えても気づく★★（Codexのレビュー35の⑤）
        raw = json.load(open(STORE, encoding="utf-8"))
        raw["hokuto::mode"]["decisions"] = [
            {"judge": "claude", "state": "HAS", "why": "全ページを読んだうえで判断しました"}]
        json.dump(raw, open(STORE, "w", encoding="utf-8"), ensure_ascii=False)
        t("★★控えから判断者を1人消したら、使わない★★"
          "／★直す前は版・状態・指紋しか見ていなかった★",
          verdict("hokuto", "mode", C)[0] == "UNKNOWN")

        raw["hokuto::mode"]["decisions"] = dec("NONE_CONFIRMED")
        json.dump(raw, open(STORE, "w", encoding="utf-8"), ensure_ascii=False)
        t("★控えの状態と、判断から導いた答えが違えば使わない★",
          verdict("hokuto", "mode", C)[0] == "UNKNOWN")

        raw["hokuto::mode"]["decisions"] = dec("HAS")
        raw["hokuto::mode"]["quotes"] = []
        json.dump(raw, open(STORE, "w", encoding="utf-8"), ensure_ascii=False)
        t("★控えから引用を消したら、「ある」を使わない★",
          verdict("hokuto", "mode", C)[0] == "UNKNOWN")

        t("　控えが無ければ UNKNOWN",
          verdict("nothing", "mode", C)[0] == "UNKNOWN")

        # ★★控えの中身をすり替えても気づく★★
        #   （2026-09-02・Codexのレビュー36の重大③）
        #   ★形を保った改変は、控え自身の指紋でしか捕まらない★
        record("swap", "mode", U, dec("HAS"), C, PAGES, Q,
               table={"headers": ["モード"], "rows": [["天国"]]})
        t("　控えたものはそのまま読める", verdict("swap", "mode", C)[0] == "HAS")
        raw = json.load(open(STORE, encoding="utf-8"))
        raw["swap::mode"]["table"] = {"headers": ["モード"],
                                      "rows": [["★すり替えた★"]]}
        json.dump(raw, open(STORE, "w", encoding="utf-8"), ensure_ascii=False)
        t("★★控えの中身をすり替えたら使わない★★"
          "／★これが無いと、正しい形の誤った表が公開候補になる★",
          verdict("swap", "mode", C)[0] == "UNKNOWN")

        raw["swap::mode"]["table"] = {"headers": ["モード"], "rows": [["天国"]]}
        raw["swap::mode"]["quotes"] = [{"url": U, "quote": "別の引用に差し替え"}]
        json.dump(raw, open(STORE, "w", encoding="utf-8"), ensure_ascii=False)
        t("★引用をすり替えても使わない★",
          verdict("swap", "mode", C)[0] == "UNKNOWN")

        # ★★本文に「\r」があっても、写しを読み戻して同じ指紋になる★★
        #   （2026-10-27・実際に起きた）＝読み戻しが改行の自動変換で
        #   「\r」を改行に変え、出典ページの本文が変わって
        #   「指紋が合いません」で何も控えられなかった（リコリコ・DMMの本文）。
        import mode_ask as _ma2
        _cr = {U: "前の行\r後ろの行\r\nその次", S: "ゾーンの話です。"}
        with tempfile.TemporaryDirectory(prefix="mvcr_") as _dir:
            _mp = os.path.join(_dir, "x_manifest.json")
            with open(_mp.replace("_manifest.json", "_corpus.txt"), "w",
                      encoding="utf-8", newline="\n") as f:
                f.write(_ma2.dump_pages(_cr))
            _back, _why = _read_corpus_file(_mp)
        t("★★本文の「\\r」が写しの読み戻しで変わらない★★"
          "／★これが無いと指紋が合わず、モード・ゾーンを1件も控えられない★",
          not _why and _back == _cr
          and _pc.manifest(_back, True)["fp"] == _pc.manifest(_cr, True)["fp"])

        # ── ★grid（当たりやすいゲーム数の表）★（2026-12-08） ──
        import mode_grid as _mg
        GP = {U: "天国モードは次回天井が短縮されます。天国は100Gまでに当選。通常Aは200Gが本命です。",
              S: "ゾーンの話です。"}
        GC = _pc.manifest(GP, True)
        GQ = [{"url": U, "quote": "天国モードは次回天井が短縮されます。"}]
        record("gt", "mode", U, dec("HAS"), GC, GP, GQ,
               table={"headers": ["モード", "見分け方", "期待"],
                      "rows": [["通常A", "なし", "200G"], ["天国", "紫", "100G"]]})
        GT = {"scope": {"from": "AT・ボーナス終了後", "hit": "AT"},
              "headers": ["G数", "通常A", "天国"],
              "rows": [["100G", "－", "天井"], ["200G", "◎", "－"]]}
        GB = {"what": "AT当選の当たりやすさ", "from": "AT終了後から数えたゲーム数", "compare": "モードごとの当選の振り分け"}
        GR = [{"row": "100G", "url": U, "quote": "天国は100Gまでに当選。"},
              {"row": "200G", "url": U, "quote": "通常Aは200Gが本命です。"}]

        def gdec(state="HAS", table=GT, other=None):
            return [{"judge": "claude", "state": state, "why": "全ページを読んだうえで判断しました",
                     "table_fp": grid_table_fp(state, table)},
                    {"judge": "codex", "state": state, "why": "全ページを読んだうえで判断しました",
                     "table_fp": grid_table_fp(state, other if other is not None else table)}]

        def gchk(**kw):
            a = dict(slug="gt", machine_url=U, decisions=gdec(), corpus=GC, pages=GP, state="HAS",
                     table=GT, basis=GB, row_quotes=GR, used_pages=[U])
            a.update(kw)
            return check_grid(**a)[0]

        t("　grid はそろっていれば通る", gchk() == "")
        _ART = _mg.to_article(GT)
        t("★控えに記事の形（role・label・note つき）を渡しても通さない★（控えは headers・rows・scope の3つ）",
          gchk(table=_ART, decisions=gdec(table=_ART)) != "")
        t("★★2AIの表が1セルでも違えば通さない★★（状態が同じでも）",
          refused(gchk(decisions=gdec(other={**GT, "rows": [["100G", "－", "天井"], ["200G", "○", "－"]]})),
                  "合意していません"))
        t("★親（モードの控え）が無ければ通さない★", refused(gchk(slug="nothing"), "親"))
        t("★親の表に無いモードの列は通さない★",
          gchk(table={**GT, "headers": ["G数", "通常A", "天国X"]},
               decisions=gdec(table={**GT, "headers": ["G数", "通常A", "天国X"]})) != "")
        t("★引用にその行のゲーム数が無ければ通さない★",
          refused(gchk(row_quotes=[GR[0], {"row": "200G", "url": U, "quote": "天国モードは次回天井"}]),
                  "ゲーム数"))
        t("★引用の無い行があれば通さない★", refused(gchk(row_quotes=GR[:1]), "引用の無い行"))
        t("★使ったページの外の引用は通さない★", refused(gchk(used_pages=[S]), "使ったページ"))
        t("★basis が無ければ通さない★", refused(gchk(basis=None), "basis"))
        t("★記号の外は通さない★",
          gchk(table={**GT, "rows": [["100G", "◯", "天井"], ["200G", "◎", "－"]]},
               decisions=gdec(table={**GT, "rows": [["100G", "◯", "天井"], ["200G", "◎", "－"]]})) != "")
        t("　「無い」は表なし・ページ1件で通る（独立2出典は求めない）",
          gchk(state="NONE_CONFIRMED", table=None, decisions=gdec("NONE_CONFIRMED", None),
               basis=None, row_quotes=None) == "")
        t("★mode・zone の check に grid を渡しても通さない★",
          refused(check("grid", U, dec("HAS"), GC, GP, GQ)[1], "check_grid"))
        record_grid("gt", U, gdec(), GC, GP, "HAS", GT, GB, GR, [U])
        t("　控えた grid を読み直せる", grid_verdict("gt", GC)[0] == "HAS")
        record("gt", "mode", U, dec("HAS"), GC, GP, GQ,
               table={"headers": ["モード", "見分け方", "期待"],
                      "rows": [["通常A", "なし", "250G"], ["天国", "紫", "100G"]]})
        t("★★親（モード）を決め直したら、古い grid は使わない★★", grid_verdict("gt", GC)[0] == "UNKNOWN")
        record_grid("gt", U, gdec(), GC, GP, "HAS", GT, GB, GR, [U])
        raw = json.load(open(STORE, encoding="utf-8"))
        raw["gt::grid"]["table"]["rows"][1][1] = "○"
        json.dump(raw, open(STORE, "w", encoding="utf-8"), ensure_ascii=False)
        t("★grid の表をすり替えたら使わない★", grid_verdict("gt", GC)[0] == "UNKNOWN")
        record_grid("gt", U, gdec(), GC, GP, "HAS", GT, GB, GR, [U])
        raw = json.load(open(STORE, encoding="utf-8"))
        raw["gt::grid"]["pages_fp"] = {}
        json.dump(raw, open(STORE, "w", encoding="utf-8"), ensure_ascii=False)
        t("★使ったページの記録を消したら使わない★", grid_verdict("gt", GC)[0] == "UNKNOWN")

        # ── 箱の状態 ──
        t("★どちらかが「ある」なら表を出す★",
          box_state("HAS", "UNKNOWN") == "HAS"
          and box_state("UNKNOWN", "HAS") == "HAS")
        t("★両方「無い」ときだけ「ありません」と書く★",
          box_state("NONE_CONFIRMED", "NONE_CONFIRMED") == "NONE_CONFIRMED")
        t("★★片方だけ「無い」では「ありません」と書かない★★"
          "／★これが無いと『モードは無いがゾーンはある機種』を誤表示する★",
          box_state("NONE_CONFIRMED", "UNKNOWN") == "UNKNOWN")
        t("　どちらも分からなければ欄ごと出さない",
          box_state("UNKNOWN", "UNKNOWN") == "UNKNOWN")
        t("　空でも落ちない", box_state("", None) == "UNKNOWN")
    finally:
        STORE = keep

    print(f"\n{ok}/{len(cases)} 合格")
    return 0 if ok == len(cases) else 1


def apply_file(path: str, read_pages=None) -> int:
    """★2AIが書いた決定ファイルのとおりに控える★（1つでも通らなければ書かない）

    決定ファイル（JSON）:
      slug / kind / machine_url / manifest（mode_ask が出したパス）/
      decisions / quotes / table

    ★本文は決定ファイルに書かせない★＝
      `mode_ask` が出した写しから読み直す。
      ★2AIが「本文にこう書いてある」と言い張れないようにする★。
    """
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict):
        print("★決定ファイルの形が違います★")
        return 1
    need = ("slug", "kind", "machine_url", "manifest", "decisions")
    miss = [k for k in need if not d.get(k)]
    if miss:
        print(f"★決定ファイルに足りないものがあります★（{miss}）")
        return 1

    mp = str(d["manifest"])
    if not os.path.isfile(mp):
        print(f"★証拠の記録が見つかりません★（{mp}）")
        return 1
    with open(mp, encoding="utf-8") as f:
        man = json.load(f)
    corpus = man.get("manifest") if isinstance(man, dict) else None
    if not isinstance(corpus, dict):
        print("★証拠の記録の形が違います★")
        return 1
    # ★★どの機種の証拠束かを照合する★★（Codexのレビュー36の重大②）
    #   ★直す前は、機種Aの証拠束で slug だけ機種Bにして控えられた★
    if man.get("slug") != d["slug"]:
        print(f"★証拠束は別の機種のものです★"
              f"（証拠束: {man.get('slug')} ／ 決定: {d['slug']}）")
        return 1
    roots = [str(x) for x in (man.get("roots") or [])]
    if not roots:
        print("★証拠束に本体URLの記録がありません★")
        return 1
    if _pc._norm(str(d["machine_url"])) not in {_pc._norm(x) for x in roots}:
        # ★下位URLを本体として渡させない★
        print(f"★本体URLが証拠束の本体一覧にありません★（{d['machine_url']}）")
        return 1

    # ★本文は写しから読み直す★（決定ファイルの言い分を信じない）
    reader = read_pages or _read_corpus_file
    pages, why = reader(mp)
    if why:
        print(f"★本文を読めません★（{why}）")
        return 1

    try:
        if d["kind"] == "grid":
            got = record_grid(d["slug"], d["machine_url"], _grid_decisions(d["decisions"]),
                              corpus, pages, str(d.get("state") or ""), d.get("table"),
                              d.get("basis"), d.get("row_quotes"), d.get("pages"))
        else:
            got = record(d["slug"], d["kind"], d["machine_url"], d["decisions"],
                         corpus, pages, d.get("quotes"), d.get("table"))
    except ValueError as e:                                  # noqa: BLE001
        print(f"★控えませんでした★ {e}")
        return 1
    print(f"控えました: {d['slug']} / {d['kind']} → {got['state']}")
    return 0


def _grid_decisions(decisions) -> list:
    """★各AIの下書き（draft）から、表の指紋を機械が計算する★（Codex review359＝合成した決定に同じ指紋を2つ書かせない）

    decisions … [{"judge","state","why","draft": 下書きのパス}]
    下書き   … {"judge","state","table"}（各AIが、相手の答えを見る前に Write で書いたもの）
    """
    if not isinstance(decisions, list):
        raise ValueError("判断は並びで渡してください")
    out = []
    for dd in decisions:
        if not isinstance(dd, dict) or not str(dd.get("draft") or "").strip():
            raise ValueError("判断ごとに下書き（draft）のパスが要ります")
        p = str(dd["draft"])
        if not os.path.isfile(p):
            raise ValueError(f"下書きが見つかりません（{p}）")
        with open(p, encoding="utf-8") as f:
            dr = json.load(f)
        if not isinstance(dr, dict):
            raise ValueError(f"下書きの形が違います（{p}）")
        j = str(dd.get("judge") or "").strip().lower()
        if str(dr.get("judge") or "").strip().lower() != j:
            raise ValueError(f"下書きの判断者が違います（{p}）")
        if str(dr.get("state") or "") != str(dd.get("state") or ""):
            raise ValueError(f"下書きの状態と判断の状態が違います（{j}）")
        out.append({"judge": j, "state": str(dd.get("state") or ""),
                    "why": str(dd.get("why") or ""),
                    "table_fp": grid_table_fp(dr.get("state"), dr.get("table"))})
    return out


def _read_corpus_file(manifest_path: str):
    """★mode_ask が書いた本文の写しを読み直す★（{URL: 本文} に戻す）。

    ★分け方は書いた側の関数を使う★（2026-09-02）＝
      同じ規則を2か所に書くと必ずずれる（実際にずれて、
      「指紋が合いません」で何も控えられなかった）。
    """
    import mode_ask as _ma
    p = manifest_path.replace("_manifest.json", "_corpus.txt")
    if not os.path.isfile(p):
        return {}, f"本文の写しがありません（{p}）"
    # ★newline="" で読む★（2026-10-27）＝改行の自動変換で本文の「\r」が
    #   改行に化け、書いたときと指紋が合わなくなる（書く側も newline="\n"）
    with open(p, encoding="utf-8", newline="") as f:
        pages = _ma.load_pages(f.read())
    if not pages:
        return {}, "本文の写しが空です"
    return pages, ""


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="モード・ゾーンの判断を控える")
    ap.add_argument("--apply", metavar="決定ファイル",
                    help="2AIが書いた決定ファイルのとおりに控える")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        raise SystemExit(selftest())
    if a.apply:
        raise SystemExit(apply_file(a.apply))
    print("使い方: python scripts/mode_verdict.py --apply <決定ファイル>"
          " ／ --selftest")
