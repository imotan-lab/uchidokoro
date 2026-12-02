# -*- coding: utf-8 -*-
"""★名鑑ごとに型式名の書き方が違うとき、2AIが「同じ機種」と決めた答えを控える★（2026-12-03）

使い方:
  python scripts/model_code_same.py --apply <決定ファイル>   … 控える
  python scripts/model_code_same.py --list [--slug X]         … 控えを見る
  python scripts/model_code_same.py --selftest

★なぜ要るか★＝型式名が名鑑ごとに食い違うと、新台の材料集めと育成は「別の機種の資料が混ざっている」
として止まる（add_machine_run.BLOCKING）。2026-12-03、スマスロゼーガペインETR（dmm_5109）で
DMM「LパチスロゼーガペインETRND06G」とパチ7「LパチスロゼーガペインETR」（後ろを省いた書き方）が食い違い、
2AIが同じ機種と決めても★答えを控える口が無く★、天井などの確定値を記事へ入れられなかった。
★機械は「後ろを省いた形なら同じ」とは決めない★（鉄則0z＝同じ機種かは2AIが決める）。

★決定ファイル★（Writeツールで書く）
  {"slug": "dmm_5109",
   "pages": [{"url": "https://p-town.dmm.com/machines/5109", "code": "LパチスロゼーガペインETRND06G"},
             {"url": "https://pachiseven.jp/machines/7466", "code": "LパチスロゼーガペインETR"}],
   "by": ["claude", "codex"], "why": "<15字以上・なぜ同じ機種と言えるか>"}
  ・pages は2AIが読んだページのURLと、そのページの型式名を全部（型式名は2通り以上）
  ・★効くのは、いま型式名を読んだ（ページ・型式名）の組の集まりが控えと完全に同じときだけ★
    （新しい書き方の型式名・新しいページ・差し替わったページがあれば控えは効かず、また止まる＝2AIが見直す・
      Codex review_mcs の2）

置き場＝Documents/uchidokoro/model_code_same.json（リポジトリの外）
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import unicodedata

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "scripts"))

import local_paths as _lp                                   # noqa: E402

STORE = _lp.doc("model_code_same.json")
MIN_WHY = 15
SLUG_RE = re.compile(r"^[a-z0-9_]{1,40}$")


def norm(code: str) -> str:
    """★比べる鍵は model_code_lookup.agree と同じ★（NFKC・空白を除く・ダッシュの種類をそろえる）"""
    t = unicodedata.normalize("NFKC", str(code or ""))
    t = re.sub(r"[\s　]+", "", t)
    return re.sub("[‐‑–—−]", "-", t)


def _read() -> dict:
    """★無いは空・壊れていたら例外★（黙って0件と読まない）"""
    if not os.path.isfile(STORE):
        return {}
    with open(STORE, encoding="utf-8") as f:
        got = json.load(f)
    if not isinstance(got, dict) or not isinstance(got.get("machines", {}), dict):
        raise ValueError("model_code_same.json の形が違います")
    return got


def decision_problems(dec) -> list:
    import confirmed_values as _cv
    if not isinstance(dec, dict):
        return ["決定ファイルが辞書ではありません"]
    ng = []
    if not SLUG_RE.match(str(dec.get("slug") or "")):
        ng.append("slug が英小文字・数字・下線ではありません")
    pages = dec.get("pages")
    if (not isinstance(pages, list)
            or not all(isinstance(x, dict) and isinstance(x.get("url"), str) and x["url"].startswith("http")
                       and isinstance(x.get("code"), str) and norm(x["code"]) for x in pages)
            or len({norm(x["code"]) for x in pages}) < 2):
        ng.append("pages（読んだページのURLと型式名）を、型式名が2通り以上になるように書きます")
    # ★判断者は文字列の配列・理由は文字列★（辞書のキーや辞書の文字列化で通さない・Codex review_mcs の4）
    by = dec.get("by")
    if (not isinstance(by, list) or not all(isinstance(x, str) for x in by)
            or _cv.judges_pair(by) is None or not _cv.judges_exact(by)):
        ng.append("判断者は claude と codex（または claude-agent-a と claude-agent-b）の組です")
    why = dec.get("why")
    if not isinstance(why, str) or len(why.strip()) < MIN_WHY:
        ng.append(f"理由が{MIN_WHY}字より短いです")
    return ng


def accepted(slug: str, pairs) -> bool:
    """★いま型式名を読んだ（ページのURL・型式名）の組の集まりが、2AIの控えと完全に同じなら True★

    ★読むたびに書くときと同じ条件を確かめる★（判断者の組・理由・2通り以上）＝満たさない控えは無かったことにする。
    控えが壊れていたら例外（呼ぶ側は止めたままにする）。
    """
    pairs = {(str(u), norm(c)) for u, c in (pairs or [])}
    if len({c for _, c in pairs}) < 2:
        return False
    rec = (_read().get("machines") or {}).get(slug)
    if not isinstance(rec, dict):
        return False
    if decision_problems({"slug": slug, **{k: rec.get(k) for k in ("pages", "by", "why")}}):
        return False
    return {(x["url"], norm(x["code"])) for x in rec["pages"]} == pairs


def record(dec: dict) -> int:
    ng = decision_problems(dec)
    if ng:
        print("★控えません★")
        for x in ng:
            print("  ・" + x)
        return 1
    data = _read() or {"schema_version": "model-code-same/v1", "machines": {}}
    data.setdefault("machines", {})[dec["slug"]] = {
        "pages": [{"url": x["url"], "code": x["code"]} for x in dec["pages"]], "by": sorted(dec["by"]),
        "why": str(dec["why"]).strip()[:500], "at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M")}
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    os.replace(tmp, STORE)
    print(f"控えました: {dec['slug']}（この型式名の食い違いでは止めません）")
    return 0


def selftest() -> int:
    import tempfile
    global STORE
    res = []

    def t(name, cond):
        res.append(bool(cond))
        print(("✅" if cond else "❌") + " " + name)

    keep = STORE
    try:
        STORE = os.path.join(tempfile.mkdtemp(prefix="mcs_"), "model_code_same.json")
        A, B, C = "https://a.invalid/1", "https://b.invalid/2", "https://c.invalid/3"
        ok = {"slug": "zzz_a", "pages": [{"url": A, "code": "LテストETRND06G"}, {"url": B, "code": "LテストETR"}],
              "by": ["claude", "codex"], "why": "機種名・導入日・メーカー・機械割が一致し同じ機種（試験）"}
        both = {(A, norm("LテストETRND06G")), (B, norm("LテストETR"))}
        t("★控える前は通さない★", accepted("zzz_a", both) is False)
        t("★決定を受け取って控える★", record(ok) == 0 and accepted("zzz_a", both) is True)
        t("　空白・全角の違いは同じ鍵（agree と同じ比べ方）",
          accepted("zzz_a", {(A, norm("LテストETRND06G")), (B, norm("Lテスト ETR"))}) is True)
        t("★★食い違いの集まりが控えと違えば通さない（新しい型式名が増えた）★★",
          accepted("zzz_a", both | {(C, "LテストXYZ")}) is False
          and accepted("zzz_a", {(A, "LテストETR"), (B, "LテストXYZ")}) is False)
        t("★★同じ略記を載せた別のページが増えた・差し替わったら通さない★★（Codex review_mcs の2）",
          accepted("zzz_a", both | {(C, norm("LテストETR"))}) is False
          and accepted("zzz_a", {(A, norm("LテストETRND06G")), (C, norm("LテストETR"))}) is False)
        t("★別の機種の控えでは通さない★", accepted("zzz_b", both) is False)
        t("★判断者が1人なら断る★", decision_problems({**ok, "by": ["claude"]}) != [])
        t("★判断者の組を混ぜたら断る★", decision_problems({**ok, "by": ["claude", "claude-agent-b"]}) != [])
        t("★★判断者を辞書で書いたら断る・理由を辞書で書いたら断る★★（Codex review_mcs の4）",
          decision_problems({**ok, "by": {"claude": False, "codex": False}}) != []
          and decision_problems({**ok, "why": {"a_really_long_field_name": None}}) != [])
        t("★理由が短ければ断る★", decision_problems({**ok, "why": "同じ"}) != [])
        t("★型式名が1通り（または同じ鍵だけ）なら断る★",
          decision_problems({**ok, "pages": ok["pages"][:1]}) != []
          and decision_problems({**ok, "pages": [{"url": A, "code": "LテストETR"},
                                                 {"url": B, "code": "Lテスト ETR"}]}) != [])
        with open(STORE, "w", encoding="utf-8") as f:
            json.dump({"machines": {"zzz_a": {"pages": ok["pages"], "by": ["claude"], "why": "短"}}}, f,
                      ensure_ascii=False)
        t("★★読める形で壊れた控え（1人・短い理由）は無かったことにする★★", accepted("zzz_a", both) is False)
        with open(STORE, "w", encoding="utf-8") as f:
            json.dump({"machines": {"zzz_a": {"pages": ok["pages"], "by": {"claude": 1, "codex": 1},
                                              "why": ok["why"]}}}, f, ensure_ascii=False)
        t("　辞書の判断者で控えた形も無かったことにする", accepted("zzz_a", both) is False)
        with open(STORE, "w", encoding="utf-8") as f:
            f.write("{壊れた")
        try:
            accepted("zzz_a", both)
            t("★控えが壊れていたら例外★（黙って通さない）", False)
        except ValueError:
            t("★控えが壊れていたら例外★（黙って通さない）", True)
    finally:
        STORE = keep
    print(f"\n{sum(res)}/{len(res)} 合格")
    return 0 if all(res) else 1


def main() -> int:
    for _st in (sys.stdout, sys.stderr):
        try:
            _st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                                # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="2AIが同じ機種と決めた型式名の食い違いを控える")
    ap.add_argument("--apply", default="")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--slug", default="")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.apply:
        with open(a.apply, encoding="utf-8") as f:
            return record(json.load(f))
    if a.list:
        for s, v in sorted((_read().get("machines") or {}).items()):
            if a.slug and s != a.slug:
                continue
            print(f"{s} {' / '.join(str(x.get('code')) + '@' + str(x.get('url')) for x in v.get('pages') or [])} "
                  f"{'・'.join(v.get('by') or [])} {v.get('at')} {v.get('why')}")
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
