# -*- coding: utf-8 -*-
"""★モードごとの「当たりやすいゲーム数」の表（◎○△）の形の決まり★（2026-12-08・運営者の要望）

  G数   | 通常A | 天国
  100G  |  －   | 天井
  200G  |  ◎   |  －

★ここは「形」だけを決める唯一の場所★＝控えを書く道具（mode_verdict）・記事の節を作る側（build_new_article）・
  公開の3つの検査（gates／audit_public／publish_new_machine）が同じ関数を読む（同じ規則を2か所に書かない）。
★記号の当否（その G数が本当に◎か）は2AIの判断★＝ここでは見ない。

使い方: python scripts/mode_grid.py --selftest
"""
from __future__ import annotations

import re
import sys

ROLE = "grid"
SECTION_TITLE = "モード・ゾーン"
FIRST_HEADER = "G数"
LABEL = "モードごとの当たりやすいゲーム数"
NOTE = ("◎＞○＞△の順に当たりやすいゲーム数です。「天井」はそのモードの天井、"
        "「－」はそのゲーム数では当選しない（ほぼしない）ことを示します。")
SYMBOLS = ("◎", "○", "△", "天井", "－")
# ★記号ごとの見た目の class★（Python の描画と machine.html の JS で同じ対応＝R15 が突き合わせる）
CELL_CLASS = {"◎": "mx-hi", "○": "mx-mid", "△": "mx-lo", "天井": "mx-ceil", "－": "mx-none"}
CEILING = "天井"
NONE_MARK = "－"
# ★ゲーム数の書き方は2つだけ★＝「100G」か「101〜200G」（数は半角・先頭の0は不可）
_POINT = re.compile(r"^([1-9][0-9]{0,4})G$")
_RANGE = re.compile(r"^([1-9][0-9]{0,4})〜([1-9][0-9]{0,4})G$")
# ★★何の当選を、どこから数えたゲーム数の表かを読者に出す★★（Codex review360 の5＝「100G ◎」がリセット後のCZか
#   AT後のATかで意味が変わるのに、見出しが同じだった）。★選ぶのは2AI・書き方は決まった形★（作文させない）。
#   選択肢に合うものが無い機種は表にしない（grid_queue --tried … NOT_APPLICABLE）。
HITS = ("CZ", "AT", "ボーナス", "CZ・AT", "CZ・ボーナス", "AT・ボーナス", "CZ・AT・ボーナス")
FROMS = ("AT・ボーナス終了後", "CZ・AT・ボーナス終了後", "設定変更後",
         # ★ボーナスの無いAT機の起点★（2026-12-09）＝「ボーナス」を含む文しか無く、ボーナスの無い機種の
         #   通常モードの表を作れなかった（2AIが「起点が合わない」で表にしなかった＝とある2・東京喰種）
         "AT終了後", "CZ・AT終了後")
_SCOPE_KEYS = {"from", "hit"}
# ★★液晶のゲーム数と実ゲーム数★★（2026-12-09・運営者「実ゲーム数なのか液晶ゲーム数なのかはっきり分けるようにしてね」）＝
#   ★書き方は2語だけ★（ここが唯一の場所＝天井の記録 confirmed_values・記事の天井の行 build_new_article・この表の見出しが読む）。
#   液晶と実が同じ機種では書かない（書くのは2AIが出典で「違う」と確かめた機種だけ）。
#   表の scope には任意の鍵 counter として入る（書かなければ今までの見出しのまま＝前の控えの指紋は変わらない）。
COUNTERS = ("液晶ゲーム数", "実ゲーム数")
_SCOPE_OPT = {"counter"}
# ★同じ意味の書き方（完全一致の名簿・比べるときだけ使う）★＝「液晶を含む」で寄せない（「液晶非連動の実G数」が液晶になる）
LCD_SAME = frozenset({"液晶ゲーム数", "液晶G数", "液晶ゲーム", "液晶G", "液晶表示", "液晶表示G数", "液晶表示ゲーム数"})
REAL_SAME = frozenset({"実ゲーム数", "実G数", "実ゲーム", "実G"})


def counter_alias(text) -> str:
    """★中身全体が液晶／実の別名なら2語のどちらか・違えば空★（完全一致だけ・NFKC と空白は詰める）"""
    import unicodedata as _ud
    s = "".join(_ud.normalize("NFKC", str(text or "")).split())
    if s in LCD_SAME:
        return "液晶ゲーム数"
    if s in REAL_SAME:
        return "実ゲーム数"
    return ""


def counters_in(text) -> set:
    """★文の中にある液晶／実の書き方（名簿の言い方も）を2語にそろえて返す★（チェッカーの呼び名の照合用）"""
    import unicodedata as _ud
    s = "".join(_ud.normalize("NFKC", str(text or "")).split())    # ★全角のＧもそろえる★（review375 の5）
    out = set()
    if any(w in s for w in LCD_SAME):
        out.add("液晶ゲーム数")
    if any(w in s for w in REAL_SAME):
        out.add("実ゲーム数")
    return out


def counter_of(note) -> str:
    """★決まった2語のどちらかなら、その語を返す★（それ以外は空＝描かない）。

    ★機械の読み取りの但し書き（「液晶G数」など）を2語へ寄せない★＝読み替えは2AIの判断（Codex review371：
      「内部G数＝実ゲーム数」と一律に扱える根拠が無い）。2AIが2語で記録したものだけが記事に出る。
    """
    import unicodedata as _ud
    s = "".join(_ud.normalize("NFKC", str(note if note is not None else "")).split())
    return s if s in COUNTERS else ""
# ★控え（と各AIの下書き）の表の形★＝見出し・行・数え方だけ（小見出しと凡例は機械が付ける＝Codex review360 の1）
_CORE_KEYS = {"headers", "rows", "scope"}
# ★記事の中の表の形★
_KEYS = {"role", "label", "headers", "rows", "note"}


def scope_problem(scope) -> str:
    if not isinstance(scope, dict) or not (_SCOPE_KEYS <= set(scope) <= _SCOPE_KEYS | _SCOPE_OPT):
        return "scope は {from, hit} か {from, hit, counter} の形です"
    if scope.get("from") not in FROMS:
        return f"scope.from は {list(FROMS)} のどれかです"
    if scope.get("hit") not in HITS:
        return f"scope.hit は {list(HITS)} のどれかです"
    # ★counter は書くなら2語のどちらか★（空文字・null で「書いた」ことにしない＝書かないなら鍵ごと省く）
    if "counter" in scope and scope.get("counter") not in COUNTERS:
        return f"scope.counter は {list(COUNTERS)} のどちらかです（液晶と実が同じ機種では鍵ごと書きません）"
    return ""


def label_for(scope: dict) -> str:
    """読者に出す小見出し＝「モードごとの当たりやすいゲーム数（AT・ボーナス終了後からのゲーム数・CZの当選）」

    counter があれば「（AT終了後からの液晶ゲーム数・CZの当選）」。
    """
    unit = scope.get("counter") if scope.get("counter") in COUNTERS else "ゲーム数"
    return f"{LABEL}（{scope['from']}からの{unit}・{scope['hit']}の当選）"


LABELS = frozenset(label_for({"from": f, "hit": h, **({"counter": c} if c else {})})
                   for f in FROMS for h in HITS for c in ("",) + COUNTERS)


def span(label) -> tuple | None:
    """「100G」→ (100, 100)／「101〜200G」→ (101, 200)／それ以外は None（逆順も None）"""
    s = str(label if label is not None else "")
    m = _POINT.match(s)
    if m:
        n = int(m.group(1))
        return (n, n)
    m = _RANGE.match(s)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return (a, b) if a < b else None
    return None


def is_grid(tbl) -> bool:
    return isinstance(tbl, dict) and tbl.get("role") == ROLE


def _body(heads, rows, mode_names=None) -> list:
    """見出しと行の形（控えの形と記事の形で共通）"""
    out = []
    if not isinstance(heads, list) or len(heads) < 2 or not all(isinstance(h, str) for h in heads):
        return out + ["見出しは「G数」と1つ以上のモード名の文字の並びです"]
    if heads[0] != FIRST_HEADER:
        out.append(f"見出しの先頭は「{FIRST_HEADER}」です")
    names = heads[1:]
    if any(not n.strip() or n != n.strip() for n in names):
        out.append("モード名が空か、前後に空白があります")
    if len(set(names)) != len(names):
        out.append("モード名が重複しています")
    if mode_names is not None:
        allowed = {str(x) for x in mode_names}
        miss = [n for n in names if n not in allowed]
        if miss:
            out.append(f"モードの表に無い名前の列があります: {miss}")
    if not isinstance(rows, list) or not rows:
        return out + ["行がありません"]
    prev = None
    ceil_at = {}
    for ri, r in enumerate(rows):
        if not isinstance(r, list) or not all(isinstance(c, str) for c in r):
            out.append(f"{ri + 1}行目が文字の並びではありません")
            continue
        if len(r) != len(heads):
            out.append(f"{ri + 1}行目の列の数が見出しと違います")
            continue
        sp = span(r[0])
        if sp is None:
            out.append(f"{ri + 1}行目のゲーム数の書き方が違います（{r[0]!r}＝100G か 101〜200G）")
        elif prev is not None and sp[0] <= prev[1]:
            out.append(f"{ri + 1}行目のゲーム数が前の行と重なるか、小さい順になっていません（{r[0]}）")
        if sp is not None:
            prev = sp
        for ci, c in enumerate(r[1:], 1):
            if c not in SYMBOLS:
                out.append(f"{ri + 1}行目の「{heads[ci]}」の記号が違います（{c!r}）")
                continue
            if ci in ceil_at and c != NONE_MARK:
                out.append(f"「{heads[ci]}」の天井より後ろの行に「－」以外があります（{r[0]}）")
            if c == CEILING:
                ceil_at.setdefault(ci, ri)
    if all(c == NONE_MARK for r in rows if isinstance(r, list) for c in r[1:]):
        out.append("全部のセルが「－」です（表にする中身がありません）")
    return out


def core_problems(core, mode_names=None) -> list:
    """★控え・下書きの表（{headers, rows, scope}）の形★"""
    if not isinstance(core, dict):
        return ["表が辞書ではありません"]
    out = []
    bad = sorted(set(core) ^ _CORE_KEYS)
    if bad:
        out.append(f"表の項目は headers・rows・scope の3つです（違い: {bad}）")
    sp = scope_problem(core.get("scope"))
    if sp:
        out.append(sp)
    return out + _body(core.get("headers"), core.get("rows"), mode_names)


def to_article(core: dict) -> dict:
    """★控えの表 → 記事の表★（小見出しと凡例は決まった文を機械が付ける）"""
    return {"role": ROLE, "label": label_for(core["scope"]),
            "headers": list(core["headers"]),
            "rows": [list(r) for r in core["rows"]], "note": NOTE}


def problems(tbl, mode_names=None) -> list:
    """★記事の中の表の形の問題を全部返す★（空なら形はよい）。

    mode_names … 親（モードの表）の1列目の名前。渡されたら、列がその中の名前だけであることまで見る。
    """
    out = []
    if not isinstance(tbl, dict):
        return ["表が辞書ではありません"]
    if tbl.get("role") != ROLE:
        return [f"role が {ROLE!r} ではありません"]
    bad = sorted(set(tbl) - _KEYS)
    if bad:
        out.append(f"知らない項目があります: {bad}")
    if not isinstance(tbl.get("label"), str) or tbl.get("label") not in LABELS:
        out.append(f"小見出しは「{LABEL}（…からのゲーム数・…の当選）」の決まった形です")
    if tbl.get("note") != NOTE:
        out.append("凡例の一文は決まった文に決めています")
    return out + _body(tbl.get("headers"), tbl.get("rows"), mode_names)


def section_problems(tables) -> list:
    """★節の中で見ること★（Codex review360＝表単体の検査だけでは、同じ節に2枚載せられた）

    ①grid は1つまで ②grid の列は、同じ節のほかの表の1列目（モードの名前）にある名前だけ
    """
    if not isinstance(tables, list):
        return []
    grids = [t for t in tables if is_grid(t)]
    if not grids:
        return []
    out = []
    if len(grids) > 1:
        out.append("当たりやすいゲーム数の表が2つ以上あります")
    names = {str(r[0]) for t in tables if isinstance(t, dict) and not is_grid(t)
             for r in (t.get("rows") or []) if isinstance(r, list) and r}
    for g in grids:
        heads = g.get("headers") if isinstance(g.get("headers"), list) else []
        miss = [h for h in heads[1:] if str(h) not in names]
        if miss:
            out.append(f"当たりやすいゲーム数の表に、モードの表に無い列があります: {miss}")
    return out


def numbers_in_quote(label, quote: str) -> bool:
    """★その行のゲーム数が、引用の中に数として在るか★（言うだけでは通さない最低限）

    点（100G）＝「100」が前に数字の続かない形で在り、すぐ後ろが G（全角・半角）か「ゲーム」。
    範囲（101〜200G）＝「101〜200G」がひと続きで在る（〜 ～ - − のどれか・前後の空白は可・「101G〜200G」も可）。
      ★後ろの端のすぐ後ろも G か「ゲーム」★（Codex review360＝「101-200.5%」が通っていた）。
    ★記号の当否は見ない★。
    """
    sp = span(label)
    if sp is None:
        return False
    q = str(quote or "")
    unit = r"\s*(?:G|Ｇ|ゲーム)"
    if sp[0] == sp[1]:
        pat = rf"(?<![0-9０-９.]){sp[0]}{unit}"
    else:
        pat = (rf"(?<![0-9０-９.]){sp[0]}\s*(?:G|Ｇ)?\s*[〜～\-−]\s*{sp[1]}{unit}")
    return re.search(pat, q) is not None


def selftest() -> int:
    ok = 0
    ng = 0

    def t(name, cond):
        nonlocal ok, ng
        print(("✅ " if cond else "❌ ") + name)
        if cond:
            ok += 1
        else:
            ng += 1

    SC = {"from": "AT・ボーナス終了後", "hit": "CZ"}
    good = {"role": ROLE, "label": label_for(SC), "note": NOTE,
            "headers": ["G数", "通常A", "天国"],
            "rows": [["100G", "－", "天井"], ["101〜200G", "◎", "－"], ["300G", "天井", "－"]]}
    t("よい表は問題なし", problems(good, ["通常A", "天国", "通常B"]) == [])
    t("親に無い列は止める", problems(good, ["通常A"]) != [])
    t("記号の外は止める", problems({**good, "rows": [["100G", "◯", "天井"]]}) != [])
    t("重なりは止める（100G と 100〜200G）",
      problems({**good, "rows": [["100G", "－", "○"], ["100〜200G", "○", "－"]]}) != [])
    t("逆順は止める", problems({**good, "rows": [["200G", "○", "－"], ["100G", "○", "－"]]}) != [])
    t("先頭の0は止める（0100G）", span("0100G") is None)
    t("範囲の逆は止める（200〜100G）", span("200〜100G") is None)
    t("天井の後ろに記号は止める",
      problems({**good, "rows": [["100G", "天井", "○"], ["200G", "○", "－"]]}) != [])
    t("全部－は止める", problems({**good, "rows": [["100G", "－", "－"]]}) != [])
    t("列の数違いは止める", problems({**good, "rows": [["100G", "－"]]}) != [])
    t("知らない項目は止める", problems({**good, "wide": True}) != [])
    t("凡例の文が違えば止める", problems({**good, "note": "別"}) != [])
    t("見出しの重複は止める", problems({**good, "headers": ["G数", "天国", "天国"]}) != [])
    t("引用：100G は「100G」で通る", numbers_in_quote("100G", "天国は100Gまでに当選"))
    t("引用：100G は「1100G」では通らない", not numbers_in_quote("100G", "1100G"))
    t("引用：100G は「100%」では通らない", not numbers_in_quote("100G", "100%"))
    t("引用：50G は「150G」では通らない", not numbers_in_quote("50G", "150G"))
    t("引用：範囲は「101〜200」で通る", numbers_in_quote("101〜200G", "101〜200G 33%"))
    t("引用：範囲は両端がばらばらでは通らない", not numbers_in_quote("101〜200G", "101G 5% / 200G 7%"))
    t("★引用：範囲の後ろの端は G かゲームが続く★（「101-200.5%」は通さない）",
      not numbers_in_quote("101〜200G", "101-200.5%"))
    t("引用：範囲は「101G〜200G」でも通る", numbers_in_quote("101〜200G", "101G～200G"))
    core = {"headers": good["headers"], "rows": good["rows"], "scope": SC}
    t("★控えの形（headers・rows・scope）はよい★", core_problems(core, ["通常A", "天国"]) == [])
    t("★控えの形から記事の形を作ると、記事の検査も通る★", problems(to_article(core), ["通常A", "天国"]) == [])
    t("★scope の無い控えは止める★", core_problems({k: v for k, v in core.items() if k != "scope"}) != [])
    t("★scope の選択肢の外は止める★", core_problems({**core, "scope": {"from": "朝一", "hit": "CZ"}}) != [])
    # ★ボーナスの無いAT機の起点を選べる★（2026-12-09・朝の更新タスク＝とある2・東京喰種の通常モードの表が
    #   「CZ・AT・ボーナス終了後」しか選べず、ボーナスの無い機種で読み違えるので表にできなかった）
    t("★起点「CZ・AT終了後」を選べる★", core_problems({**core, "scope": {"from": "CZ・AT終了後", "hit": "CZ"}}) == [])
    t("★起点「AT終了後」を選べる★", core_problems({**core, "scope": {"from": "AT終了後", "hit": "AT"}}) == [])
    t("★起点の小見出しは決まった形に入る★",
      problems({**good, "label": label_for({"from": "CZ・AT終了後", "hit": "CZ"})}) == [])
    # ★見出しの文字そのものを確かめる★（Codex の指摘＝生成と許可リストが同じ label_for なので、
    #   label_for が起点をボーナス付きに書き換えても上の試験は緑のまま）
    for _fr in ("CZ・AT終了後", "AT終了後"):
        _art = to_article({**core, "scope": {"from": _fr, "hit": "CZ"}})
        t(f"★記事の小見出しが「{_fr}からのゲーム数」の全文になる★",
          _art["label"] == f"モードごとの当たりやすいゲーム数（{_fr}からのゲーム数・CZの当選）"
          and problems(_art, ["通常A", "天国"]) == [])
    # ★★液晶ゲーム数と実ゲーム数★★（2026-12-09・運営者の指示）
    for _cn in COUNTERS:
        _art = to_article({**core, "scope": {"from": "AT終了後", "hit": "CZ", "counter": _cn}})
        t(f"★counter「{_cn}」の小見出しは「AT終了後からの{_cn}」の全文になる★",
          _art["label"] == f"モードごとの当たりやすいゲーム数（AT終了後からの{_cn}・CZの当選）"
          and problems(_art, ["通常A", "天国"]) == [])
    t("★counter の無い控えの小見出しは今までのまま★（前の控えの指紋・記事が変わらない）",
      to_article(core)["label"] == label_for(SC) and "ゲーム数・" in label_for(SC)
      and not any(c in label_for(SC) for c in COUNTERS))
    t("★counter が2語の外なら止める★",
      core_problems({**core, "scope": {**SC, "counter": "液晶G数"}}) != [])
    t("★counter が空文字なら止める★（書かないなら鍵ごと省く）",
      core_problems({**core, "scope": {**SC, "counter": ""}}) != [])
    t("★scope に知らない鍵があれば止める★", core_problems({**core, "scope": {**SC, "x": "液晶ゲーム数"}}) != [])
    t("counter_of：2語はそのまま（全角・空白はそろえる）",
      counter_of(" 液晶ゲーム数 ") == "液晶ゲーム数" and counter_of("実ゲーム数") == "実ゲーム数")
    t("★counter_of：機械の読み取りの書き方は寄せない★（「液晶G数」「内部G数」は空）",
      counter_of("液晶G数") == "" and counter_of("内部G数") == "" and counter_of(None) == "")
    t("★counters_in：呼び名の古い書き方（実G数）も実ゲーム数として見つける★",
      counters_in("AT間（実G数）") == {"実ゲーム数"} and counters_in("通常（液晶G数）") == {"液晶ゲーム数"}
      and counters_in("AT間") == set() and counters_in("AT間（実Ｇ数）") == {"実ゲーム数"})
    t("★counter_alias：中身全体が別名のときだけ★",
      counter_alias("実Ｇ数") == "実ゲーム数" and counter_alias("液晶G数") == "液晶ゲーム数"
      and counter_alias("有利区間の実ゲーム数") == "" and counter_alias("実ゲーム数ではない") == "")
    t("★記事の小見出しが決まった形の外なら止める★", problems({**good, "label": LABEL}) != [])
    t("★小見出しが文字でなくても例外にせず止める★（Codex review361）", problems({**good, "label": []}) != [])
    mt = {"headers": ["モード", "天井"], "rows": [["通常A", "600G"], ["天国", "100G"]]}
    t("節：モードの表と grid 1つはよい", section_problems([mt, good]) == [])
    t("★節：grid が2つは止める★", section_problems([mt, good, good]) != [])
    t("★節：モードの表に無い列は止める★", section_problems([{**mt, "rows": [["通常A", "600G"]]}, good]) != [])
    print(f"{ok}/{ok + ng} 合格")
    return 1 if ng else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:                                        # noqa: BLE001
        pass
    if "--selftest" in sys.argv:
        raise SystemExit(selftest())
    print("使い方: python scripts/mode_grid.py --selftest")
