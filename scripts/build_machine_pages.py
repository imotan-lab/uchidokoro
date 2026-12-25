"""
machine.html を元に、各 machines/{slug}/index.html を「中身が静的HTMLに焼き込まれた」実コンテンツページとして生成する。

【プリレンダリングの目的（2026-06 収益化/SEO対応）】
従来は machine.html を丸ごとコピーするだけで、本文・title・h1 は JS が machines.json /
machine-details を fetch して後から描画する「空シェル」だった。若いサイトは Google が JS を
後回しにするため「クロール済み・インデックス未登録」が多発し、AdSense にも「中身の無いページ」
に見えていた。本スクリプトはビルド時に下記を静的HTMLへ直接書き出し、クローラが JS 実行を待たずに
本文を読めるようにする（チェッカー等の動的UIは従来通り JS のまま）。

書き込む要素:
1. <base href="/"> を <head> 直後に挿入
2. <title> / <meta name="description"> を機種別に生成（meta-auto.js と同じロジック）
3. <link rel="canonical"> を /machines/{slug}/ に
4. <h1 id="machineTitle"> に機種名
5. <p id="heroSub"> に lead
6. <div id="articleSections"> に各セクション（machine.html の JS と同じ構造）
7. <tbody id="infoTableBody"> に factTable

machine.html 側の JS は articleSections / infoTableBody を innerHTML="" でクリアしてから再描画する
ため、プリレンダHTMLと二重描画にはならない（最終表示はJS版が権威）。

使い方:
    python scripts/build_machine_pages.py
"""

from __future__ import annotations
import html
import json
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import page_decision as _pd  # noqa: E402  ★区分の唯一の判定箇所★

BASE = Path(__file__).resolve().parent.parent

# settei バッジのクラス対応（machine.html の badgeClass と一致させる）
BADGE_CLASS = {"hint": "settei-hint", "weak": "settei-weak", "mid": "settei-mid",
               "strong": "settei-strong", "ok": "settei-ok"}


def esc(s) -> str:
    """テキストをHTMLエスケープ（& < > とダブルクォート）。"""
    return html.escape("" if s is None else str(s), quote=True)


# ★★記事データに許した印は、ブラウザと同じく印として描く★★（2026-11-09）
#   machine.html は記事の本文・要約の箱を innerHTML で描くので、データの `<br>` は改行になる。
#   ここは esc() で文字にしていたので、★事前に作るページ（Googleが読む・JSが動く前の画面）
#   には「<br>」という文字がそのまま出ていた★（31機種の要約の箱・ジャシンちゃんの本文）。
#   許す印の名簿は gates._ALLOWED_TAGS（公開の関所が、これ以外の「<」と属性を拒否している）。
#   ★属性つきの形は戻さない★（文字のまま＝関所が先に止める形）。
import gates as _gates  # noqa: E402

_SAFE_TAG_ESC = re.compile(r"&lt;\s*(/?)\s*(%s)\s*/?\s*&gt;"
                           % "|".join(_gates._ALLOWED_TAGS), re.I)


def safe_tags(escaped: str) -> str:
    """esc() 済みの文字のうち、許した印（属性なし）だけを印に戻す。"""
    def _one(m):
        name = m.group(2).lower()
        if name == "br":
            return "<br>"
        return f"<{m.group(1)}{name}>"
    return _SAFE_TAG_ESC.sub(_one, escaped)


def md(text) -> str:
    """簡易Markdown：エスケープ後に **xxx** → <strong>xxx</strong>（machine.html の md() 相当）。"""
    if not isinstance(text, str):
        return esc(text)
    out = safe_tags(esc(text))
    # esc後でも ** は不変なので強調変換できる
    out = re.sub(r"\*\*([^*]+?)\*\*", r"<strong>\1</strong>", out)
    # ★~~x~~ は公式が否定した噂の取り消し線だけ★（machine.html の md() と同じ・2026-11-05）
    return re.sub(r"~~([^~]+?)~~", r"<del>\1</del>", out)


def jp_date(date_str: str) -> str:
    if not date_str:
        return ""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", str(date_str))
    if not m:
        return ""
    return f"{int(m.group(2))}月{int(m.group(3))}日"


def extract_pochipochi_reasons(template: str) -> dict:
    """machine.html の pochipochiStatus ロジックから「ポチポチくん非対応」の
    slug → 理由 を抽出する（noSettingDiff / noAnalysis）。machine.html を単一情報源とし、
    SEO文言（title/description）とプリレンダHTMLのリンク無効化をここに同期させる（誤情報防止）。
    preview 機種は status で別途判定するためここには含めない。"""
    reasons = {}
    for var in ("noSettingDiff", "noAnalysis"):
        m = re.search(r"const\s+" + var + r"\s*=\s*\[(.*?)\]", template, re.S)
        if not m:
            continue
        # 理由文字列も machine.html から読む（build側ハードコードだと二重管理でズレる）
        rm = re.search(var + r"\.includes\(slug\)\)\s*return\s*\{[^}]*reason:\s*\"([^\"]+)\"", template)
        reason = rm.group(1) if rm else "非対応"
        for slug in re.findall(r"'([^']+)'", m.group(1)):
            reasons.setdefault(slug, reason)
    # ★★2AIが決めたポチポチくんの対応は、手作りの名簿より先に効かせる★★（2026-10-19）
    #   控え（assets/data/pochipochi.json）に表がある機種は「使える」（値は空文字）、
    #   「設定差なし」と決めた機種はその理由。どれが控え由来かは POCHI_DATA_KEY に残す
    #   （記事ページは machine.html も同じ控えを読む・判定は pochipochi_state の1か所）。
    import pochipochi as _pp
    store = _pp.load()                     # ★読めなければ止める（黙って空にしない）★
    data = set()
    for slug in store["configs"]:
        reasons[slug] = ""
        data.add(slug)
    for slug in store["no_diff"]:
        reasons[slug] = _pp.NO_DIFF_REASON
        data.add(slug)
    reasons[POCHI_DATA_KEY] = frozenset(data)
    return reasons


POCHI_DATA_KEY = "\x00pochipochi-data"


def pochipochi_state(machine: dict, pochipochi_reasons: dict) -> tuple:
    """★ポチポチくんを使えるか（使える, 理由）を決める唯一の場所★（2026-10-19）

    ①2AIの控え（表がある＝使える／設定差なし）②新台経路・preview は解析待ち
    ③手作りの名簿（設定差なし・未判明）④それ以外は使える。machine.html の
    pochipochiStatus と同じ順番（ブラウザ側も同じ控えを先に見る）。
    """
    slug = machine["slug"]
    if slug in pochipochi_reasons.get(POCHI_DATA_KEY, ()):
        r = pochipochi_reasons[slug]
        return (r == "", r)
    if _pd.machine_class(machine) != "LEGACY_COMPLETE":
        return (False, "解析データ判明後に対応")
    if slug in pochipochi_reasons:
        return (False, pochipochi_reasons[slug])
    return (True, "")


LEGACY_ABOUT_FULL = "天井・狙い目・やめどき"


def legacy_about(machine: dict) -> str:
    """★昔の機種が題名で名乗る中身★（2026-11-11）＝チェッカーのデータだけで決める（文の言い回しは見ない）。

    ・チェッカーが無い          … 天井が分かっていれば「天井・スペック」、無ければ「設定判別・スペック」（BT・Aタイプ）
    ・見える欄の狙い目が全部「設定狙い」の番兵（99999）か空 … 天井が分かっていれば「天井・設定判別」、無ければ「設定判別・スペック」
    ・それ以外                  … 今までどおり「天井・狙い目・やめどき」
    天井が分かっている＝機種行の tenjo_games / tenjo_display か、見える欄の ceiling（番兵未満の整数）。
    """
    import target_display as _td
    ck = machine.get("checker")
    ceil = bool(machine.get("tenjo_games") or machine.get("tenjo_display"))
    if not isinstance(ck, dict) or not ck:
        return "天井・スペック" if ceil else "設定判別・スペック"
    for md in ck.get("modes") or []:
        c = _td.mode_conf(ck, (md or {}).get("key")) if isinstance(md, dict) else None
        if isinstance(c, dict) and not _td.is_off(c) and type(c.get("ceiling")) is int \
                and 0 < c["ceiling"] < _td.NO_TARGET:
            ceil = True
    if _td.expected_axes(ck):
        return LEGACY_ABOUT_FULL
    return "天井・設定判別" if ceil else "設定判別・スペック"


def summary_boxes_of(machine: dict, detail) -> list:
    """★狙い目早見表に出す箱★（machine.html の renderSummaryGrid と同じ決まり・2026-12-25）

    ・記事に要約の箱（summaryBoxes）があれば、それ
    ・無ければ、一覧の狙い目の文（strategy）を「狙い目」の箱1つとして出す
    ・どちらも無ければ空（ページは早見表の枠ごと隠す）
    ★直す前★＝箱が無い機種で「天井」という見出しの下に狙い目の文を出し、「ヤメ時 -」の箱も並べていた
    （見出しと中身が食い違う・昔の機種4台）。
    """
    own = (detail or {}).get("summaryBoxes")
    if isinstance(own, list) and own:
        return own
    strategy = machine.get("strategy")
    if isinstance(strategy, str) and strategy:
        return [{"label": "狙い目", "role": "target", "value": strategy}]
    return []


def has_checker_data(machine: dict) -> bool:
    """★狙い目チェッカーの箱を出す機種か★（machine.html の _noChecker と同じ決まり・2026-12-25）

    機種行に checker が無い・空なら出さない（入力欄だけ出て、数値を入れると undefined が表示されていた・5機種）。
    """
    ck = machine.get("checker")
    return isinstance(ck, dict) and bool(ck)


def build_title_desc(machine: dict, pochipochi_available: bool = True,
                     detail: dict | None = None) -> tuple[str, str]:
    """meta-auto.js と同じ title / description を生成。
    pochipochi_available=False の機種はSEO文言に『ポチポチくん対応』を入れない
    （非対応機種で対応と宣伝する誤情報を防ぐ）。"""
    name = machine.get("name", "")
    strategy = machine.get("strategy", "") or ""
    info = machine.get("info", "") or ""
    cls = _pd.machine_class(machine)
    is_preview = cls == "LEGACY_PREVIEW"
    release_jp = jp_date(machine.get("release_date", ""))

    if cls in ("AUTO_INDEXABLE", "AUTO_PENDING"):
        # ★新台経路: 実在する内容だけを名乗る★（2026-08-04・Codex70〜72回目）
        #   天井・狙い目は載っていないので名乗らない。
        #   時間で嘘になる語（導入予定・導入前・先行）も使わない。
        title = (machine.get("seo") or {}).get("title") \
            or f"{name} スペック・基本情報"
        # ★狙い目が画面に出ていないのに「狙い目」と名乗らない★（2026-11-10）＝
        #   線を書き換えると指紋が外れ、翌朝の育成で付け直すまで狙い目は出ない
        if detail is not None:
            import build_new_article as _bna
            import target_projection as _tpj
            if title == _bna.seo_title(name, True, True) and not _tpj.synced(machine, detail):
                title = _bna.seo_title(name, True, False)
        # ★説明文も題名と同じ中身を名乗る★（2026-11-10）＝題名の機種名の後ろ（天井・狙い目 など）をそのまま使う。
        #   ★「（公式確認）」は書かない★＝導入日はDMMの値で、メーカー公式で確かめたものではない
        about = (title[len(name):].strip() if name and title.startswith(name) else "") \
            or "スペック・基本情報"
        desc = (f"{name}の{about}。確認が取れた項目のみ"
                "掲載しています。未掲載の項目は確認でき次第更新します。"
                + (f"登場時期は{release_jp}。" if release_jp else ""))
        return title, desc
    if is_preview:
        # ★時間で嘘になる語（導入予定・導入前）と「天井・狙い目」の名乗りをやめた★
        #   （2026-08-04・Codex70回目。8/3導入後も「導入予定」のmeta説明が残っていた）
        title = f"{name} スペック・基本情報｜解析判明次第更新"
        desc = (f"{name}のスペック・基本情報。確認が取れた項目のみ掲載し、"
                "解析データが判明次第、随時更新します。"
                + (f"登場時期は{release_jp}。" if release_jp else ""))
    elif legacy_about(machine) != LEGACY_ABOUT_FULL:
        # ★昔の機種も載っている中身だけを名乗る★（2026-11-11・運営者の判断「1A」）＝ジャグラーなど天井も狙い目も無い機種と、
        #   チェッカーの無い機種が「天井・狙い目」と名乗っていた。判定はチェッカーのデータだけで決める（legacy_about）
        about = legacy_about(machine)
        tail = "小役カウンター ポチポチくん対応" if pochipochi_available else "スペック・立ち回りガイド"
        title = f"{name} {about}｜{tail}"
        desc = (f"{name}の{about}を解説。"
                + (f"{strategy}。" if strategy else (f"{info}。" if info else ""))
                + ("小役カウンター ポチポチくんで設定判別も可能です。" if pochipochi_available else ""))
    elif pochipochi_available:
        title = f"{name} 天井・狙い目・やめどき｜小役カウンター ポチポチくん対応"
        if strategy:
            desc = f"{name}の天井・狙い目・やめどき・設定差を徹底解説。{strategy}。小役カウンター ポチポチくんで設定判別も可能。期待値重視の立ち回りガイド。"
        else:
            desc = f"{name}の天井・狙い目・やめどき・設定差を徹底解説。小役カウンター ポチポチくんで設定判別も可能。{info}の立ち回りを期待値重視でサポート。"
    else:
        title = f"{name} 天井・狙い目・やめどき｜期待値・立ち回りガイド"
        if strategy:
            desc = f"{name}の天井・狙い目・やめどき・設定差を徹底解説。{strategy}。期待値重視の立ち回りをサポートします。"
        else:
            desc = f"{name}の天井・狙い目・やめどき・設定差を徹底解説。{info}の立ち回りを期待値重視でサポートします。"
    return title, desc


# ★未確認の箱に付ける目印★（2026-08-04・Codex77回目の指摘1）
#   ページ全体で文字列を数える形だと、別の場所に同じ文言を置くだけで
#   数がそろってしまう。**どの項目が未確認か**を構造で示す。
PENDING_ATTR = "data-pending-section"


def section_attrs(section: dict) -> str:
    """★全部の箱に目印を付ける★（2026-08-04・Codex78回目の指摘1）

    ページ側の**欠落・重複・順番・中身**を確かめられるようにするため、
    未確認の箱だけでなく全セクションに `data-section` を付ける。
    """
    from build_new_article import is_pending_body as _pending
    title = section.get("title", "")
    out = f' data-section="{esc(title)}"'
    # ★見分けるのは build_new_article の1か所★（2026-08-12・依頼160のP2-7）
    if _pending(section.get("body")):
        out += f' {PENDING_ATTR}="{esc(title)}"'
    return out


def _mode_title() -> str:
    from build_new_article import MODE_TITLE
    return MODE_TITLE


def render_mode_list(section: dict, body: list) -> str:
    """★★モード・ゾーンは「天井などの表」＋「見分け方の表」の2種類の表で出す★★（2026-12-08・運営者
    「Cが見慣れてるかなぁ」＝大手サイトに多い形。東京喰種で4通りを画像で見比べて選んだ）。
    ★データ（headers / rows / note）は今までどおり★で、描き方だけ変える。
    ①表ごとに「1列目＋最後の列」の表（モードと次に期待できるところ）を先に全部出す
    ②そのあと、真ん中の列（見分け方など）がある表ごとに「1列目＋真ん中の列」の表を出す
    　（見出しの札＝真ん中の列の見出し）
    空のセルしか無い行は、その表には出さない。断り書きは同じものを1回だけ、最後に出す。
    ★列の選び方は位置だけで決める★（どの列が何の話かを機械に判断させない）。
    ★前の形（2026-11-17〜・名前の下に説明を1行ずつ）は3列の表が4〜5文字で折り返すのでやめていた★＝
    この形は2列の表なので、その折り返しは起きない。
    ★machine.html の JS（モード・ゾーンの分岐）と同じ作り★（食い違うと R15 が落ちる）。"""
    import mode_grid as _mg
    alltables = section.get("tables") or []
    # ★当たりやすいゲーム数の表（role=grid）は分けて、天井などの表のすぐ後に1つの表のまま出す★（2026-12-08）
    grids = [t for t in alltables if _mg.is_grid(t)]
    tables = [t for t in alltables if not _mg.is_grid(t)]
    h = f'<h3 class="article-title">{esc(section.get("title", ""))}</h3>'

    def _table(heads, cols, rows):
        out = ('<table class="data-table mz-table"><tr>'
               + "".join(f"<th>{esc(heads[j]) if j < len(heads) else ''}</th>" for j in cols)
               + "</tr>")
        for cells in rows:
            out += "<tr>" + "".join(
                f"<td>{md(cells[j]) if j < len(cells) else ''}</td>" for j in cols) + "</tr>"
        return out + "</table>"

    def _filled(r, js):
        return any(j < len(r) and str(r[j]).strip() for j in js)

    def _grid(g):
        """★◎○△の表★＝1列目（G数）＋モードの列をそのまま。記号ごとに class（色は CSS）"""
        heads = g.get("headers") or []
        out = (f'<p class="settei-sub-label">{esc(g.get("label", ""))}</p>'
               '<table class="data-table mx-table"><tr>'
               + "".join(f"<th>{esc(x)}</th>" for x in heads) + "</tr>")
        for r in g.get("rows") or []:
            out += "<tr>" + "".join(
                (f"<td>{esc(c)}</td>" if j == 0
                 else f'<td class="{_mg.CELL_CLASS.get(c, "mx-none")}">{esc(c)}</td>')
                for j, c in enumerate(r)) + "</tr>"
        out += "</table>"
        if g.get("note"):
            out += f'<p class="settei-note">{esc(g["note"])}</p>'
        return out

    def _rows(tbl):
        return [r if isinstance(r, list) else [r] for r in tbl.get("rows", [])
                if (r if isinstance(r, list) else [r])]

    for tbl in tables:
        heads = tbl.get("headers", []) or []
        rows = _rows(tbl)
        last = max(len(heads), max((len(r) for r in rows), default=0)) - 1
        cols = [0] if last <= 0 else [0, last]
        mid = list(range(1, last))
        # ★説明の列が全部空の行も名前だけは残す★（Codex review356 の2＝名前ごと消えていた）
        keep = [r for r in rows if _filled(r, cols[1:]) or not _filled(r, mid)] \
            if len(cols) > 1 else rows
        if not keep:
            continue
        if tbl.get("label"):
            h += f'<p class="settei-sub-label">{esc(tbl["label"])}</p>'
        h += _table(heads, cols, keep)
    for g in grids:
        h += _grid(g)
    for tbl in tables:
        heads = tbl.get("headers", []) or []
        rows = _rows(tbl)
        last = max(len(heads), max((len(r) for r in rows), default=0)) - 1
        mid = list(range(1, last))
        if not mid:
            continue
        keep = [r for r in rows if _filled(r, mid)]
        if not keep:
            continue
        cap = "・".join(str(heads[j]) for j in mid if j < len(heads) and str(heads[j]).strip())
        # ★表の条件（label）を見分け方の札にも付ける★（Codex review356 の2＝天井などの表が出ないと条件が消えていた）
        if tbl.get("label"):
            cap = f'{tbl["label"]}の{cap}' if cap else str(tbl["label"])
        if cap:
            h += f'<p class="settei-sub-label">{esc(cap)}</p>'
        h += _table(heads, [0] + mid, keep)
    seen = []
    for tbl in tables:
        n = tbl.get("note")
        if n and n not in seen:
            seen.append(n)
    h += "".join(f'<p class="settei-note">{esc(n)}</p>' for n in seen)
    h += "".join(f'<p class="article-body">{md(t)}</p>' for t in body)
    return h


def render_section(section: dict) -> str:
    """1セクションを machine.html の JS と同じ構造の静的HTMLに。"""
    title = section.get("title", "")
    stype = section.get("type")
    body = section.get("body") or []
    if isinstance(body, str):  # 文字列を1文字ずつ<p>化する不具合の防御（2026-07-10）
        body = [x.strip() for x in body.splitlines() if x.strip()] or [body]
    body = [t for t in body if isinstance(t, str) and t.strip()]  # 空段落<p></p>の防御（2026-07-12）

    if stype == "rumor":
        paras = "".join(f'<p class="rumor-body">{md(t)}</p>' for t in body)
        inner = (f'<h3 class="article-title">{esc(title)}</h3>'
                 f'<div class="rumor-box"><p class="rumor-label">⚠ 噂・未確定情報</p>{paras}</div>')
        return f'<div class="article-item"{section_attrs(section)}>{inner}</div>'

    if stype == "table" and title == _mode_title():
        return f'<div class="article-item"{section_attrs(section)}>{render_mode_list(section, body)}</div>'

    if stype == "table":
        # ★★ふつうの表★★（2026-08-31・運営者の要望③の土台）
        #   `settei` と違って、バッジも凡例も持たない。
        #   ★セルは文字列だけ★（受け取る側でも同じ線を引く）。
        h = f'<h3 class="article-title">{esc(title)}</h3>'
        for tbl in (section.get("tables") or []):
            if tbl.get("label"):
                h += f'<p class="settei-sub-label">{esc(tbl["label"])}</p>'
            heads = "".join(f"<th>{esc(x)}</th>"
                            for x in tbl.get("headers", []))
            h += f'<table class="data-table"><tr>{heads}</tr>'
            for row in tbl.get("rows", []):
                cells = row if isinstance(row, list) else [row]
                h += "<tr>" + "".join(f"<td>{md(c)}</td>"
                                      for c in cells) + "</tr>"
            h += "</table>"
            if tbl.get("note"):
                h += f'<p class="settei-note">{esc(tbl["note"])}</p>'
        h += "".join(f'<p class="article-body">{md(t)}</p>' for t in body)
        return f'<div class="article-item"{section_attrs(section)}>{h}</div>'

    if stype == "settei":
        tables = section.get("tables")
        legend = ('<div class="settei-legend">'
                  '<span class="settei-legend-item"><span class="settei-legend-badge settei-weak">弱</span>弱示唆</span>'
                  '<span class="settei-legend-item"><span class="settei-legend-badge settei-mid">中</span>中示唆</span>'
                  '<span class="settei-legend-item"><span class="settei-legend-badge settei-strong">強</span>強示唆</span>'
                  '<span class="settei-legend-item"><span class="settei-legend-badge settei-ok">確</span>高設定確定/有力</span>'
                  '</div>')
        h = f'<h3 class="article-title">{esc(title)}</h3>{legend}'
        wide = " settei-table--wide" if (tables and any(t.get("wide") for t in tables)) else ""
        if tables:
            for tbl in tables:
                h += f'<p class="settei-sub-label">{esc(tbl.get("label",""))}</p>'
                headers = "".join(f"<th>{esc(hh)}</th>" for hh in tbl.get("headers", []))
                h += f'<table class="settei-table{wide}"><tr>{headers}</tr>'
                for row in tbl.get("rows", []):
                    # 行の全セルを出力（旧実装は2セル固定で、4列表のREG・合算列が消えていた・2026-07-13修正）
                    cells = row if isinstance(row, list) else [row]
                    tds = []
                    for c in cells:
                        if isinstance(c, dict):
                            tds.append(f'<td><span class="settei-badge {BADGE_CLASS.get(c.get("badge",""), "")}">{esc(c.get("text",""))}</span></td>')
                        else:
                            tds.append(f"<td>{esc(c)}</td>")
                    h += "<tr>" + "".join(tds) + "</tr>"
                h += "</table>"
                if tbl.get("note"):
                    h += f'<p class="settei-note">{esc(tbl["note"])}</p>'
        elif section.get("rows"):
            h += '<table class="settei-table"><tr><th>要素</th><th>示唆</th></tr>'
            for row in section["rows"]:
                if isinstance(row, list):
                    c0, c1 = (row + ["", ""])[:2]
                else:
                    c0, c1 = row.get("trigger", ""), row.get("hint", "")
                if isinstance(c1, dict):
                    badge = f'<span class="settei-badge {BADGE_CLASS.get(c1.get("badge",""), "")}">{esc(c1.get("text",""))}</span>'
                else:
                    badge = esc(c1)
                h += f"<tr><td>{esc(c0)}</td><td>{badge}</td></tr>"
            h += "</table>"
        return f'<div class="article-item"{section_attrs(section)}>{h}</div>'

    # default
    paras = "".join(f'<p class="article-body">{md(t)}</p>' for t in body)
    return (f'<div class="article-item"{section_attrs(section)}>'
            f'<h3 class="article-title">{esc(title)}</h3>{paras}</div>')


def build_jsonld(machine: dict, canonical_url: str, title: str, desc: str) -> str:
    """Article + BreadcrumbList のJSON-LDを静的HTMLへ焼き込む（meta-auto.jsは既存があればスキップする）。"""
    name = machine.get("name", "")
    article = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": title,
        "description": desc,
        "image": "https://uchidokoro.com/assets/img/ogp.png",
    }
    # 日付は出力しない（2026-07-12・チャッピーレビュー反映）：
    # release_date=機種の導入日であり「記事の公開日」ではない。正確な記事公開日を持たないため
    # datePublishedは省略（schema.org/Google仕様上いずれも任意）。導入日は本文・factTable側の情報として扱う。
    # dateModifiedも毎日の全機種再ビルドで日付が動き信頼性が下がるため出力しない
    article.update({
            "author": {"@type": "Organization", "name": "うちどころ。", "url": "https://uchidokoro.com"},
            "publisher": {"@type": "Organization", "name": "うちどころ。", "url": "https://uchidokoro.com",
                          "logo": {"@type": "ImageObject", "url": "https://uchidokoro.com/assets/img/ogp.png"}},
            "mainEntityOfPage": {"@type": "WebPage", "@id": canonical_url},
    })
    ld = [
        article,
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "うちどころ。", "item": "https://uchidokoro.com/"},
                {"@type": "ListItem", "position": 2, "name": name, "item": canonical_url},
            ],
        },
    ]
    payload = json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json">{payload}</script>'


PLACEHOLDER_HTML = """<!doctype html>
<html lang="ja"><head>
<base href="/">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>準備中 | うちどころ。</title>
<link rel="stylesheet" href="assets/css/practical.css">
</head><body>
<main class="wrap">
<h1>準備中です</h1>
<p>このページの数値は出典の確認が済んでいないため、いまは公開していません。
確認ができ次第あらためて掲載します。</p>
<p><a href="index.html">トップページへ戻る</a></p>
</main>
</body></html>
"""


class TemplateError(RuntimeError):
    """テンプレートと生成器の食い違い（差し込み先が無い／複数ある）。"""




def replace_once(text: str, needle: str, repl: str) -> str:
    """★差し込み先がちょうど1つあることを確かめてから置き換える★

    （2026-07-30・Codex 15巡目 (a)-1）
      これまでは `replace(..., 1)` だったので、テンプレートの目印が
      無くなっていても**黙って何もせず**、テンプレートの固定文がそのまま
      全機種のページに残った。生成器と検査器が同じテンプレートを読むため、
      作り直して比べても一致してしまう（共通原因の故障）。
      差し込み先が0個でも2個以上でも止める。
    """
    n = text.count(needle)
    if n != 1:
        raise TemplateError(
            f"テンプレートの差し込み先が {n} 箇所です（1箇所であるべき）: {needle[:60]}")
    return text.replace(needle, repl, 1)


def prepare_template(template: str) -> str:
    """テンプレートを機種ページ用に整える（1回だけ行う前処理）。

    ★★base タグは「字面」ではなく「構造」で見る★★
    （2026-08-31・実際に事故を起こした）＝
    直す前は `"<base " not in template` だったので、
    ★JSのコメントに `<base href="/">` と書いただけで「もう入っている」と
    誤認し、120ページから実タグが消えた★
    （ロゴ・ナビ・記事データの取得が全部404になる状態）。
    """
    import html_check as _hcb
    if not _hcb.parse(template).bases:
        template = re.sub(r"(<head[^>]*>)", r'\1\n<base href="/">', template, count=1)
    # ★入れたあとに、構造で確かめる★（1つだけ・行き先は "/"）
    _bp = _hcb.base_problem(template)
    if _bp:
        raise TemplateError("ひな型の base タグがおかしいです: " + _bp)
    # テンプレ由来の robots meta（machine.html自体のnoindex）を除去。
    # complete機種はnoindex無し(index)、preview機種は下で noindex,follow を再付与する
    return re.sub(r'<meta name="robots"[^>]*>(<!--.*?-->)?\n?', "", template)


RELATED_BEGIN = "<!-- RELATED-BEGIN -->"
RELATED_END = "<!-- RELATED-END -->"
RELATED_MAX = 8
_RELATED_TMPL = re.compile(
    r'<div class="article-block is-hidden" id="relatedBlock">\s*'
    r'<h2 class="block-label">▶ 関連機種</h2>\s*'
    r'<div id="relatedList" class="related-list"></div>\s*</div>')
_RELATED_SPAN = re.compile(re.escape(RELATED_BEGIN) + r".*?" + re.escape(RELATED_END), re.S)
# ★シリーズの言葉★＝machine.html の renderRelated と同じ（原作を持たないパチスロ固有のシリーズ）
_RELATED_SERIES = (("okidoki", ("沖ドキ",)), ("juggler", ("ジャグラー",)), ("hanahana", ("ハナハナ",)),
                   ("banchou", ("番長",)), ("yoshimune", ("吉宗",)), ("sengoku", ("戦国乙女",)),
                   ("god", ("ミリオンゴッド", "神々")))


def _rel_orig(m):
    o = m.get("original") if isinstance(m.get("original"), dict) else {}
    return o.get("search") or o.get("title") or None


def _rel_series_id(m):
    seo = m.get("seo") if isinstance(m.get("seo"), dict) else {}
    hay = str(m.get("name") or "") + " " + str(seo.get("title") or "")
    for sid, kws in _RELATED_SERIES:
        if any(k in hay for k in kws):
            return sid
    return None


def _rel_series_name(m):
    s = m.get("series")
    return s if isinstance(s, str) and s else None


def related_slugs(machine: dict, rows: list) -> list:
    """★記事ページに書く「関連機種」の並び★（2026-11-19）

    ①同じ原作・同じシリーズ（machine.html の renderRelated と同じ決まり）を一覧の順で
    ②足りなければ、一覧（machines.json）の並びで前後に近い機種で埋める（後ろ→前の順に交互）。
    ★リンク先は検索に載せる機種だけ★（noindex の機種・区分が読めない機種は外す）。最大 RELATED_MAX 本。
    なぜ＝記事どうしの静的リンクが0本で、Googleが記事を「つながっていない＝重要でない」と見て
    149機種のうち54機種しか登録していなかった（2026-11-19の Search Console）。
    """
    slug = machine.get("slug")

    def ok(m):
        try:
            return _pd.machine_class(m) in ("LEGACY_COMPLETE", "AUTO_INDEXABLE")
        except Exception:                                 # noqa: BLE001
            return False

    order = [m for m in rows if isinstance(m, dict) and m.get("slug")]
    cand = [m for m in order if m.get("slug") != slug and ok(m)]
    co, cs, cn = _rel_orig(machine), _rel_series_id(machine), _rel_series_name(machine)
    out = [m for m in cand
           if (co and _rel_orig(m) == co) or (cs and _rel_series_id(m) == cs)
           or (cn and _rel_series_name(m) == cn)][:RELATED_MAX]
    picked = {m["slug"] for m in out}
    pos = next((i for i, m in enumerate(order) if m.get("slug") == slug), len(order))
    usable = {m["slug"] for m in cand}
    for d in range(1, len(order) + 1):
        if len(out) >= RELATED_MAX:
            break
        for j in (pos + d, pos - d):
            if 0 <= j < len(order) and len(out) < RELATED_MAX:
                m = order[j]
                if m["slug"] in usable and m["slug"] not in picked:
                    out.append(m)
                    picked.add(m["slug"])
    return [(m["slug"], str(m.get("name") or m["slug"])) for m in out]


def _load_rows_for_related():
    try:
        rows = json.loads((BASE / "assets" / "data" / "machines.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = rows.get("machines") if isinstance(rows, dict) else rows
    return rows if isinstance(rows, list) else []


def fill_related(html_out: str, machine: dict, rows=None) -> str:
    """ひな型の空の関連機種の箱を、リンクを書いた箱（目印つき）に置き換える。

    ★目印のあいだは、保存済みのページと比べるときに比べない★（`mask_related`）＝
    中身がほかの機種の行（一覧）で決まるので、夜に新台が1件増えるたびに
    ほかの全ページが「古い」扱いになり、関所が夜の公開を止めてしまうため。
    中身はそのページを作り直すたびに新しくなる。
    """
    if rows is None:
        rows = _load_rows_for_related()
    found = _RELATED_TMPL.findall(html_out)
    if len(found) != 1:
        raise TemplateError(f"関連機種の箱が {len(found)} 箇所です（1箇所であるべき）")
    links = related_slugs(machine, rows)
    if links:
        items = "".join(f'<a class="related-item" href="/machines/{s}/">{esc(n)}</a>' for s, n in links)
        block = ('<div class="article-block" id="relatedBlock">\n'
                 '      <h2 class="block-label">▶ 関連機種</h2>\n'
                 f'      <div id="relatedList" class="related-list">{items}</div>\n    </div>')
    else:
        block = found[0]
    return _RELATED_TMPL.sub(lambda _m: RELATED_BEGIN + block + RELATED_END, html_out, count=1)


def mask_related(text: str) -> str:
    """★保存済みのページと作り直した姿を比べる前に、関連機種の箱を伏せる★（fill_related を参照）"""
    return _RELATED_SPAN.sub(RELATED_BEGIN + RELATED_END, text)


def render_page(template: str, machine: dict, detail: dict | None,
                pochipochi_reasons: dict, pochipochi_public: bool = True,
                rows: list | None = None) -> str:
    """1機種ぶんのHTMLを作る。★入力（machine / detail）だけで出力が決まる★

    （2026-07-30・Codex 14巡目 (a)-1）
      成果物の検査は「この関数に公開データを入れ直した結果と1バイトも違わないか」で行う。
      そのため、この関数は外部の状態を読まない（引数だけで決まる）必要がある。
    ★例外は関連機種の箱だけ★（2026-11-19）＝一覧（rows・省略時は machines.json）で決まる。
      保存済みのページと比べる所は `mask_related` で伏せてから比べる。
    """
    slug = machine["slug"]
    html_out = template
    canonical_url = f"https://uchidokoro.com/machines/{slug}/"

    # canonical（★個数を数えてから置き換える★・Codex 16巡目 (a)-5）
    canon_pat = re.compile(r'<link\s+rel="canonical"[^>]*>')
    n_canon = len(canon_pat.findall(html_out))
    if n_canon > 1:
        raise TemplateError(f"canonical が {n_canon} 箇所あります（1箇所であるべき）")
    if n_canon == 1:
        html_out = canon_pat.sub(f'<link rel="canonical" href="{canonical_url}">', html_out, count=1)
    else:
        html_out = replace_once(html_out, "</head>", f'<link rel="canonical" href="{canonical_url}">\n</head>')

    # title / description（meta-auto.js 同等・ポチポチくん対応表記は非対応機種で外す）
    # ★公開版では「ポチポチくん対応」と名乗らない★（Codex 14巡目 (a)-3）
    #   成果物の setting.html は準備中ページに差し替えているので、
    #   対応と書けばSEO文言もリンクも実態と食い違う。
    if not pochipochi_public:
        pp_available, pp_reason = False, "準備中"
    else:
        # ★判定は pochipochi_state の1か所★（2AIの控え→解析待ち→名簿の順）
        pp_available, pp_reason = pochipochi_state(machine, pochipochi_reasons)
    title, desc = build_title_desc(machine, pp_available, detail)
    html_out = replace_once(html_out, "<title>機種ページ | うちどころ。</title>",
                                f"<title>{esc(title)}</title>")
    html_out = replace_once(html_out, 
        '<meta name="description" content="機種ごとの狙い目記事ページです。結論と要点をスマホ向けに表示します。">',
        f'<meta name="description" content="{esc(desc)}">')

    # OGP（SNSシェア用・meta-auto.js も後で更新するが静的にも焼く）
    html_out = replace_once(html_out, 
        '<meta property="og:title" content="機種ページ | うちどころ。">',
        f'<meta property="og:title" content="{esc(title)}">')
    html_out = replace_once(html_out, 
        '<meta property="og:description" content="機種ごとの狙い目記事ページです。結論と要点をスマホ向けに表示します。">',
        f'<meta property="og:description" content="{esc(desc)}">')
    html_out = replace_once(html_out, 
        '<meta property="og:url" content="https://uchidokoro.com/machine.html">',
        f'<meta property="og:url" content="{canonical_url}">')

    # Twitter Card（meta-auto.js はプリレンダ済みで上書きしないため静的に焼く）
    html_out = replace_once(html_out, 
        '<meta name="twitter:card" content="summary_large_image">',
        '<meta name="twitter:card" content="summary_large_image">\n'
        f'<meta name="twitter:title" content="{esc(title)}">\n'
        f'<meta name="twitter:description" content="{esc(desc)}">\n'
        '<meta name="twitter:site" content="@uchidokoro">\n'
        '<meta name="twitter:image" content="https://uchidokoro.com/assets/img/ogp.png">')

    # ポチポチくん導線：非対応機種は初期HTML段階でリンクを無効化して焼く
    # （JS実行前・JS無効・クローラーに「対応機能あり」と誤認させない。inline styleは使わずclassで）
    if not pp_available:
        for anchor_id, cls in (("settingHeroLink", "btn-settei btn-settei--wide"),
                               ("settingToolLink", "btn-show-all btn-show-all--center")):
            pat = re.compile(r'<a id="' + anchor_id + r'"[^>]*>小役カウンター ポチポチくん →</a>')
            n = len(pat.findall(html_out))
            if n != 1:      # ★0件を黙って通さない★（Codex 16巡目 (a)-5）
                raise TemplateError(
                    f"ポチポチくん導線 {anchor_id} が {n} 箇所です（1箇所であるべき）")
            html_out = pat.sub(
                f'<a id="{anchor_id}" class="{cls} is-disabled" aria-disabled="true" '
                f'title="{esc(pp_reason)}">小役カウンター ポチポチくん（{esc(pp_reason)}）</a>',
                html_out, count=1)

    # h1 機種名
    html_out = replace_once(html_out, 
        '<h1 id="machineTitle" class="page-title">機種名</h1>',
        f'<h1 id="machineTitle" class="page-title">{esc(machine["name"])}</h1>')

    # ★「当サイトの目安です」の併記を、必要な表示面すべてに出す★
    #   （Codex 13巡目 (b)-4 / 14巡目 (a)-8）
    #   以前は hero の1箇所だけで、`surfaces` を読んでいなかった。
    html_out = insert_disclaimer(html_out, machine)

    # JSON-LD（Article + BreadcrumbList）を静的に焼き込み
    html_out = replace_once(html_out,
        "</head>", build_jsonld(machine, canonical_url, title, desc) + "\n</head>")

    # ★関連機種のリンクを最初からHTMLに書く★（2026-11-19・Googleに登録されない対策）
    html_out = fill_related(html_out, machine, rows)

    # noindex の付与は区分で決める（2026-08-04・Codex71〜72回目）:
    #   LEGACY_PREVIEW / AUTO_PENDING = noindex,follow ／
    #   LEGACY_COMPLETE / AUTO_INDEXABLE = 付けない。
    #   ★緊急overrideはここで読まない★（render_page は「引数だけで出力が決まる」
    #     契約。override は判定書を作る側＝page_decision.decide が適用済み）
    if _pd.machine_class(machine) in ("LEGACY_PREVIEW", "AUTO_PENDING"):
        html_out = replace_once(html_out,
            "</head>", '<meta name="robots" content="noindex,follow">\n</head>')
    # ★2026-07-24: AdSenseローダーの注入を全機種で停止（Phase 0・止血）★
    #   承認ゲート（ads = public && index && page_review approved && content_hash一致）の
    #   実装後、承認済みページだけで再開する。無条件注入に戻さないこと。

    # ★本文が空でも差し込み先の個数は確かめる★（Codex 16巡目 (a)-5）
    #   先行記事（記事が空）のときに早期returnしていたので、
    #   本文まわりの目印が消されていても気づけなかった。
    for anchor in ('<p id="heroSub" class="hero-sub"></p>',
                   '<div id="articleSections"></div>',
                   '<tbody id="infoTableBody"></tbody>',
                   '<table id="summaryGrid" class="summary-grid"></table>'):
        n = html_out.count(anchor)
        if n != 1:
            raise TemplateError(f"本文の差し込み先が {n} 箇所です（1箇所であるべき）: {anchor}")

    if not isinstance(detail, dict) or not detail:
        return html_out

    lead = detail.get("lead", "") or ""
    if lead:
        html_out = replace_once(html_out, 
            '<p id="heroSub" class="hero-sub"></p>',
            f'<p id="heroSub" class="hero-sub">{esc(lead)}</p>')
    sections = detail.get("sections") or []
    if sections:
        sections_html = "".join(render_section(s) for s in sections)
        html_out = replace_once(html_out, 
            '<div id="articleSections"></div>',
            f'<div id="articleSections">{sections_html}</div>')
    fact = detail.get("factTable") or [["機種名", machine["name"]]]
    rows_html = "".join(f"<tr><th>{safe_tags(esc(r[0]))}</th><td>{safe_tags(esc(r[1]))}</td></tr>"
                        for r in fact if len(r) >= 2)
    html_out = replace_once(html_out, 
        '<tbody id="infoTableBody"></tbody>',
        f'<tbody id="infoTableBody">{rows_html}</tbody>')
    # summaryBoxes をプリレンダ（machine.html の renderSummaryGrid と同じ2列組み）
    summary_boxes = summary_boxes_of(machine, detail)
    srows = ""
    for i in range(0, len(summary_boxes), 2):
        a = summary_boxes[i]
        cell_a = (f'<span class="s-label">{esc(a.get("label",""))}</span>'
                  f'<span class="s-value">{safe_tags(esc(a.get("value","")))}</span>')
        if i + 1 < len(summary_boxes):
            b = summary_boxes[i + 1]
            cell_b = (f'<span class="s-label">{esc(b.get("label",""))}</span>'
                      f'<span class="s-value">{safe_tags(esc(b.get("value","")))}</span>')
            srows += f"<tr><td>{cell_a}</td><td>{cell_b}</td></tr>"
        else:
            srows += f"<tr><td>{cell_a}</td><td></td></tr>"
    html_out = replace_once(html_out, 
        '<table id="summaryGrid" class="summary-grid"></table>',
        f'<table id="summaryGrid" class="summary-grid">{srows}</table>')
    return html_out


# 「目安です」を出す位置（公開データの surfaces → 差し込む目印）
# ★実際のテンプレートに存在する文字列を使うこと★（Codex 15巡目 (b)-2）
#   `<section id="checkerCard"` は machine.html に存在せず、
#   checker 面が必要な最初の機種で必ず止まる状態だった。
DISCLAIMER_ANCHORS = {
    "hero": '<p id="heroSub"',
    "checker": '<div class="checker-card">',
    "detail.sections": '<div id="articleSections">',
}
# surfaces の名前 → 実際に置く場所（machine 側の面はすべて hero にまとめる）
SURFACE_TO_ANCHOR = {
    "checker": "checker",
    "detail.sections": "detail.sections",
}


def disclaimer_of(machine: dict) -> tuple[str | None, list]:
    req = machine.get("display_requirements")
    text = req.get("disclaimer") if isinstance(req, dict) else None
    surfaces = req.get("surfaces") if isinstance(req, dict) else None
    if not isinstance(text, str) or not text.strip():
        d = machine.get("disclaimer")
        text = d if isinstance(d, str) and d.strip() else None
    return text, (surfaces if isinstance(surfaces, list) else [])


def disclaimer_anchors(machine: dict) -> list:
    """この機種で「目安です」を置くべき場所（重複なし・順序固定）。"""
    text, surfaces = disclaimer_of(machine)
    if not text:
        return []
    spots = ["hero"]      # 機種の要約は必ず hero に付ける
    for s in surfaces:
        a = SURFACE_TO_ANCHOR.get(s)
        if a and a not in spots:
            spots.append(a)
    return spots


def insert_disclaimer(html_out: str, machine: dict) -> str:
    text, _ = disclaimer_of(machine)
    if not text:
        return html_out
    block = f'<p class="site-disclaimer">{esc(text)}</p>\n'
    for spot in disclaimer_anchors(machine):
        anchor = DISCLAIMER_ANCHORS[spot]
        if anchor not in html_out:
            # ★置けない面があったら黙って諦めない★（Codex 14巡目 (a)-8）
            raise RuntimeError(
                f"{machine.get('slug','?')}: 「{text}」を {spot} に置けません"
                f"（テンプレートに {anchor} が無い）")
        html_out = replace_once(html_out, anchor, block + anchor)
    return html_out


def render_all(source_root: Path) -> tuple[dict, list, list]:
    """公開用の機種ページを**描くだけ**（書き込みはしない）。

    ★条件7の設計★（2026-07-30・Codex 23巡目）
      公開HTMLを書けるのは build_pages_artifact.py だけにするため、
      ここは `{相対パス: HTML}` を返す純粋な描画関数にする。

    source_root : 公開データ（assets/data/public/）を含む作業ツリー
    戻り値      : (作ったページ, 準備中に置き換える機種, 作れなかった機種)
    """
    sys.path.insert(0, str(BASE / "scripts"))
    import safe_json as _sj

    pub_dir = source_root / "assets" / "data" / "public"
    pub_file = pub_dir / "machines.public.json"
    pub_details = pub_dir / "machine-details"
    if not pub_file.is_file() or not pub_details.is_dir():
        raise RuntimeError(f"公開データがありません: {pub_file}")

    machines_all = _sj.read_rows(source_root / "assets" / "data" / "machines.json")
    pub_rows = _sj.read_rows(pub_file)
    public_by_slug = {r["slug"]: r for r in pub_rows
                      if isinstance(r.get("slug"), str) and r["slug"]}

    template = prepare_template((source_root / "machine.html").read_text(encoding="utf-8"))
    reasons = extract_pochipochi_reasons(template)

    pages: dict = {}
    blocked: list = []
    broken: list = []
    # ★行番号は enumerate で数える★（Codex 26巡目 (b)-2）
    #   len(pages)+len(blocked) は二重計上で、先頭行が「0番目」になっていた。
    for row_no, m in enumerate(machines_all, start=1):
        slug = m.get("slug")
        if not isinstance(slug, str) or not slug:
            # ★行の中身は出さない★（同 (a)-4）未公開の見出しをキーに入れられる。
            broken.append(f"{row_no}行目: slug の型が不正")
            continue
        if slug not in public_by_slug:
            blocked.append(slug)
            pages[f"machines/{slug}/index.html"] = PLACEHOLDER_HTML
            continue
        # ★1件壊れても残りを列挙する★（同 (b)-3）
        #   読み込みと描画を同じ try に入れ、その機種だけ失敗させる。
        try:
            detail = _sj.read_json(pub_details / f"{slug}.json",
                                   expect=dict, allow_missing=True, default=None)
            pages[f"machines/{slug}/index.html"] = render_page(
                template, public_by_slug[slug], detail, reasons, pochipochi_public=False)
        except Exception as e:
            broken.append(f"{row_no}行目 {slug}: {type(e).__name__}")
    return pages, blocked, broken


# ★旧形式ページの目印★（この文言が全ページに入っていることを機械的に確かめる）
#   machine.html のテンプレートに直接書いてある。ここと食い違ったら生成を止める。
LEGACY_NOTE = ("数値は当サイトでまとめた整理です。"
               "確認は順次進めています。")


def _rebuild_auto(slug: str) -> int:
    """★新台経路のページを1枚だけ描き直す★（2026-08-21・台帳#434）

    ★なぜ要るのか★
      `--legacy` は「公開中の危険な記述を消す手段が無いのは本末転倒」
      という理由で作られた。★新台経路には、その手段が無いままだった★。
      実際 garei_zero_re は、記事データから型式名を消したのに
      公開HTMLには残り続けていた（CLAUDE.md「型式名は記事に書かない」に反する）。

    ★抜け道にしないための線★
      ①**1機種ずつしか描き直せない**（一括再生成にならない）
        ＝もとの拒否が守っていたのは「翌朝の一括再生成が noindex を剥がす」こと。
      ②描くのは `publish_new_machine.render()`
        ＝★そのページを最初に作ったのと同じ関数★（別の描き方を持ち込まない）
      ③書く前に `publish_new_machine.check_page()` を通す
      ④★区分が動いていたら書かない★
        ＝いまのページの noindex の有無と、判定書の区分が食い違ったら断る。
        （2026-08-21・Codexの再指摘。★直す前は「いまが新台経路か」しか
          見ておらず、判定書だけ変えれば noindex を外せた★）
      ⑤★noindex が消えていたら書かない★
      ⑥★記事データ・機種データ・値の検査も通す★
        （check_detail / check_machine / check_only_allowed_values /
          check_page に detail を渡す）
        ＝★直す前は check_page しか通していなかった★ので、
          記事データを変えてから実行すればそのままHTMLへ届けられた。
      ⑦★公開ロックを通す★＝夜の公開処理と同時に書かない
      ⑧公開データ（assets/data/public/）は読まない
        ＝裏取り済みとして公開する経路には決してならない
    """
    sys.path.insert(0, str(BASE / "scripts"))
    import publish_new_machine as _pub
    import safe_json as _sj3

    rows = _sj3.read_rows(BASE / "assets" / "data" / "machines.json")
    hit = [m for m in rows if m.get("slug") == slug]
    if len(hit) != 1:
        print(f"★{slug} が machines.json に {len(hit)} 件です（1件でないと触りません）★")
        return 1
    machine = hit[0]
    cls = _pd.machine_class(machine)
    if cls not in ("AUTO_INDEXABLE", "AUTO_PENDING"):
        print(f"★{slug} は新台経路の機種ではありません（{cls}）。"
              "旧形式なら --legacy を使ってください★")
        return 1

    dpath = BASE / "assets" / "data" / "machine-details" / f"{slug}.json"
    if not dpath.is_file():
        print(f"★{slug} の記事データがありません★")
        return 1
    detail = _sj3.read_json(dpath, expect=dict)

    out = BASE / "machines" / slug / "index.html"
    if not out.is_file():
        print(f"★{slug} の公開ページがありません（新しく作る経路ではありません）★")
        return 1
    before = out.read_text(encoding="utf-8")

    # ★★いまのページと同じ区分でしか描き直さない★★
    #   （2026-08-21・Codexの再指摘）
    #   ★直す前の穴★＝「いまが新台経路か」しか見ていなかったので、
    #     ①既存HTMLは AUTO_PENDING（noindex）
    #     ②machines.json の判定書が AUTO_INDEXABLE に変わる
    #     ③--rebuild-auto を実行
    #   とすると★noindex を外したHTMLを書けた★＝
    #   区分を上げる正しい経路（公開判定）を迂回できた。
    #   ★この経路は「誤りを消す」ためのもの★なので、
    #   区分を動かすのは仕事ではない。動いていたら断る。
    was_noindex = ("noindex" in before)
    want_noindex = (cls == "AUTO_PENDING")
    if was_noindex != want_noindex:
        print(f"★{slug} は区分が動いています"
              f"（いまのページ: {'noindex あり' if was_noindex else 'noindex なし'}"
              f" ／ 判定書: {cls}）。"
              "この経路では区分を変えません★")
        print("  区分を変えるのは公開判定の仕事です"
              "（apply_indexing_policy / 新台の公開経路）")
        return 1

    html = _pub.render(slug, machine, detail)

    # ★書く前に確かめる★
    if want_noindex and "noindex" not in html:
        print("★描き直したページに noindex がありません。書きません★")
        return 1
    if not want_noindex and "noindex" in html:
        print("★検索に載せる区分なのに noindex が入っています。書きません★")
        return 1
    # ★★記事データと機種データも検査する★★（2026-08-21・Codexの再指摘）
    #   ★直す前は check_page しか通していなかった★＝
    #   記事データを変えてから実行すれば、その変更をそのままHTMLへ届けられた。
    problems = []
    problems += _pub.check_detail(slug, detail)
    problems += _pub.check_machine(slug, machine)
    problems += _pub.check_only_allowed_values(slug, machine, detail, html)
    problems += _pub.check_page(slug, html, expect_noindex=want_noindex,
                                detail=detail)
    if problems:
        print("★描き直したページが検査を通りません。書きません★")
        for x in problems[:5]:
            print("  ✗ " + str(x)[:120])
        return 1

    if html == before:
        print(f"{slug}: 変わりません（描き直す必要がありませんでした）")
        return 0

    # ★公開ロックを通す★（2026-08-21・Codexの再指摘）
    #   夜の公開処理と同時に走ると、同じページを2つの処理が書きうる。
    with _pub._OnlyOne():
        tmp = out.with_suffix(".html.tmp")
        tmp.write_text(html, encoding="utf-8", newline="")
        os.replace(tmp, out)
    print(f"{slug}: 描き直しました（{len(before)} → {len(html)} 字・区分 {cls}）")
    return 0


def _build_legacy(only_slug: str | None = None) -> int:
    """★いま公開中の旧形式ページを作り直す★（2026-07-30・Codex「これだけはやれ」③）

    ここは `LEGACY_UNVERIFIED` だけを作る経路。裏取り済みとして公開する道には
    決してならないよう、次の3つで縛る（詳細は main() の docstring）。
      1. 裏取りゲートが**有効なら実行しない**
      2. 公開データ（assets/data/public/）を一切読まない
      3. 全ページに旧形式の目印が入っていることを確かめ、
         1枚でも欠けたら**1枚も書かずに**終わる
    """
    import safe_json as _sj2
    import preview_site as _pv

    machines = _sj2.read_rows(BASE / "assets" / "data" / "machines.json")
    # ★新台経路（page-decision/v1）の機種を旧statusロジックで再生成しない★
    #   （2026-08-04・Codex72回目。ここで除外しないと、翌朝の一括再生成が
    #     AUTO_PENDING の noindex を剥がし、AUTO_INDEXABLE に旧タイトルを焼く）
    # ★区分は machine_class で判定する★（壊れた判定書は例外で止まる＝
    #   「AUTOだから除外」で成功扱いにしない・Codex73回目の指摘6）
    auto_slugs = [m["slug"] for m in machines
                  if _pd.machine_class(m) in ("AUTO_INDEXABLE", "AUTO_PENDING")]
    if only_slug and only_slug in auto_slugs:
        print(f"★{only_slug} は新台経路（page-decision/v1）の機種です。"
              "この経路（--legacy）では作り直せません★")
        return 1
    if auto_slugs:
        print(f"新台経路の機種 {len(auto_slugs)} 件はこの経路では触りません: "
              + ", ".join(auto_slugs[:5])
              + (" ほか" if len(auto_slugs) > 5 else ""))
        machines = [m for m in machines if m["slug"] not in set(auto_slugs)]
    # ★1機種だけ直せるようにする★（2026-07-30・Codex指摘6）
    #   全機種を書き直す作りだったので、
    #     ①更新タスクの「1日1機種」が実際には全機種だった
    #     ②新台タスクが machines.json に行を足した翌朝、そのページはまだ無いので
    #       「未公開ページを作ろうとした」と**全件が中止**していた
    #   ＝2本に分けたことで互いを止め合う経路になっていた。
    if only_slug:
        machines = [m for m in machines if m.get("slug") == only_slug]
        if not machines:
            print(f"★machines.json に {only_slug} がありません★")
            return 1
        if not (BASE / "machines" / only_slug / "index.html").is_file():
            print(f"★{only_slug} はまだ公開していません（ここでは作れません）★")
            return 1
    template = prepare_template((BASE / "machine.html").read_text(encoding="utf-8"))

    # 2) authoring の記事だけを読む（公開データは触らない）
    detail_dir = BASE / "assets" / "data" / "machine-details"
    pochipochi_reasons = extract_pochipochi_reasons(template)

    pages: dict = {}
    broken: list = []
    for machine in machines:
        slug = machine["slug"]
        detail = None
        dp = detail_dir / f"{slug}.json"
        if dp.is_file():
            try:
                detail = _sj2.read_json(dp, expect=dict)
            except Exception as e:
                print(f"★記事データが読めません: {slug}: {type(e).__name__}: {e}")
                broken.append(slug)
                continue
        try:
            pages[f"machines/{slug}/index.html"] = render_page(
                template, machine, detail, pochipochi_reasons, True)
        except Exception as e:
            print(f"★ページを作れません: {slug}: {type(e).__name__}: {e}")
            broken.append(slug)

    if broken:
        print(f"★{len(broken)} 機種が作れませんでした → 1枚も書きません: {broken}")
        return 1
    if not pages:
        print("★1機種も作れませんでした★")
        return 1

    # 3) 旧形式の目印が全ページにあること（無ければ1枚も書かない）
    missing = [rel for rel, h in pages.items() if LEGACY_NOTE not in h]
    if missing:
        print(f"★旧形式の目印が {len(missing)} ページに入っていません → 1枚も書きません")
        for rel in missing[:5]:
            print(f"  ✗ {rel}")
        print("  machine.html の文言と LEGACY_NOTE を一致させてください:")
        print("  " + LEGACY_NOTE)
        return 1

    # 目印が「本当に表示される場所」にあることも確かめる（コメント内だけは不可）
    hidden = [rel for rel, h in pages.items()
              if LEGACY_NOTE not in _pv.strip_html_comments(h)]
    if hidden:
        print(f"★目印がコメント内にしかないページが {len(hidden)} 枚 → 1枚も書きません")
        return 1

    # 4) ★すでに公開しているページだけを対象にする★（Codex指摘1・2026-07-30）
    #   目印があることは「未照合と書いてある」ことしか保証しない。
    #   新しい slug を machines.json に足せば、この経路で**新規ページも作れた**。
    #   新台の公開は裏取りを通った経路（build_pages_artifact）の仕事なので、
    #   ここは「いま公開しているページを直す」ことだけに限る。
    existing = {rel for rel in pages if (BASE / rel).is_file()}
    new_pages = sorted(set(pages) - existing)
    if new_pages:
        print(f"★まだ公開していないページを {len(new_pages)} 件作ろうとしました → 中止")
        for rel in new_pages[:5]:
            print(f"  ✗ {rel}")
        print("  新しい機種の公開は裏取りを通る経路の仕事です（ここでは作れません）")
        return 1

    # 5) ★いったん別の場所に書いて、全部そろってから置き換える★
    #   途中で失敗したときに「半分だけ新しいページ」が残らないようにする。
    tmp = BASE / "_legacy.next"
    if tmp.exists():
        shutil.rmtree(tmp)
    try:
        for rel, h in pages.items():
            out = tmp / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(h, encoding="utf-8", newline=chr(10))
        # 書いた物をもう一度読み直して、目印が本当に入っているか確かめる
        for rel in pages:
            got = (tmp / rel).read_text(encoding="utf-8")
            if LEGACY_NOTE not in _pv.strip_html_comments(got):
                print(f"★書き出した物に目印がありません: {rel} → 1枚も置き換えません")
                return 1
        for rel in pages:
            out = BASE / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(tmp / rel, out)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)
    print(f"旧形式ページを作り直しました: {len(pages)} 機種")
    print("  （全ページに旧形式の目印つき・裏取り済みとしては公開していません）")
    return 0


def main(preview: bool = False, legacy: bool = False,
         legacy_slug: str | None = None):
    """preview=True のときは .preview-site/ にだけ書く（公開されない写し）。

    ★2026-07-30・移行手順2で --allow-ungated を廃止した★
      以前は「裏取りゲートが無効でも、承知のうえなら本番のHTMLを上書きしてよい」
      という抜け道があった。フラグ1つで公開物が書けてしまうので廃止し、
      裏取り前の内容は **公開されない写し（.preview-site/）にしか出せない** ようにした。

    ★legacy=True＝旧形式ページの作り直し★（2026-07-30・Codex「これだけはやれ」③）
      --allow-ungated を廃止した結果、**いま公開中の旧形式ページを直す手段が
      無くなった**（記事本文はHTMLに焼き込まれていて、JSONを直しても届かない）。
      東京喰種の矛盾のような、公開中の危険な記述を消せないのは本末転倒。

      ただし --allow-ungated の復活ではない。向きが逆で、抜け道にならない:
        - `--allow-ungated`：ゲートが**無効でも**公開物を書けた（ゲート回避）
        - `--legacy`       ：ゲートが**有効になったら使えない**（旧形式専用）
      さらに
        - 公開データ（assets/data/public/）は一切読まない
          ＝裏取り済みとして公開する経路には決してならない
        - 全ページに旧形式の目印（LEGACY_NOTE）が入っていることを確認し、
          1枚でも欠けたら**何も書かずに止める**（fail-closed）
    """
    sys.path.insert(0, str(BASE / "scripts"))
    import preview_site as _pv

    if legacy and preview:
        # ★--preview --legacy で本番パスへ書けていた★（Codex指摘1・2026-07-30）
        #   legacy を先に見ていたので、preview を付けても公開パスに書いていた。
        print("★--preview と --legacy は同時に使えません★")
        print("  写しを見るなら --preview だけ、公開ページを直すなら --legacy だけ。")
        return 1
    if legacy:
        return _build_legacy(legacy_slug)

    # ★書き出せるのは3通りだけ★（2026-10-01・検査スイッチの撤去で公開物の組み立て経路は無い）
    #   --legacy [--slug X] … いま公開中のページを作り直す
    #   --rebuild-auto X    … 新台経路の1機種を作り直す
    #   --preview           … 公開されない写し（.preview-site/）に書く
    if not preview:
        print("★--legacy / --rebuild-auto / --preview のどれかを付けてください★")
        return 1
    out_root = _pv.PREVIEW_DIR
    # 機種の一覧（＝ページを持ちうるslugの全体）は authoring から取る。
    # 公開が止まった機種にも「準備中」ページを置き換えるために必要。
    import safe_json as _sj2
    machines = _sj2.read_rows(BASE / "assets" / "data" / "machines.json")
    template = (BASE / "machine.html").read_text(encoding="utf-8")

    blocked_by_claim = {}
    detail_dir_override = None
    # 写しは「裏取り前の内容を見るため」のものなので、止めずに全機種を出す。
    # 代わりに全ページへ noindex・バナー・目印が入り、robots.txt は全面Disallow。
    _pv.ensure_scaffold()
    print(f"☆写しを作ります（公開されません）: {out_root.name}/ ☆")

    template = prepare_template(template)
    # ポチポチくん非対応slug→理由（machine.htmlのpochipochiStatusと同期）
    pochipochi_reasons = extract_pochipochi_reasons(template)
    # ★公開版では setting.html を準備中に差し替えるので「対応」と名乗らない★
    pochipochi_public = bool(preview)

    # 公開時は公開データの記事、写しのときだけ authoring の記事
    detail_dir = detail_dir_override or (BASE / "assets" / "data" / "machine-details")
    broken_details: list = []
    generated_slugs: list = []
    generated = 0
    prerendered = 0
    for machine in machines:
        slug = machine["slug"]
        if slug in blocked_by_claim:
            # ★★「作らない」だけでは古い誤情報が残り続ける★★（Codex 10巡目 (a)-2）
            # ★ここは写し専用★（公開物は build_pages_artifact.py が書く・条件7）
            _pv.write_html(f"machines/{slug}/index.html", PLACEHOLDER_HTML)
            continue

        detail = None
        dp = detail_dir / f"{slug}.json"
        if dp.is_file():
            try:
                detail = _sj2.read_json(dp, expect=dict)
            except Exception as e:
                # ★★読めない記事を「本文なし」で公開しない★★（Codex 11巡目 (b)-4）
                print(f"★記事データが読めません: {slug} ({dp.name}) "
                      f"{type(e).__name__}: {e}")
                broken_details.append(slug)
                continue
            # ★空の記事（先行記事）は「本文を焼いた」に数えない★（Codex 16巡目 (b)-4）
            if isinstance(detail, dict) and detail:
                prerendered += 1

        try:
            html_out = render_page(template, machine, detail,
                                   pochipochi_reasons, pochipochi_public)
        except Exception as e:
            print(f"★ページを作れません: {slug}: {type(e).__name__}: {e}")
            broken_details.append(slug)
            continue

        # ★ここは写し専用★（公開物は build_pages_artifact.py が書く・条件7）
        _pv.write_html(f"machines/{slug}/index.html", html_out)
        generated += 1
        generated_slugs.append(slug)

    # ★★公開してよい機種の名簿を書き出す★★（Codex 11巡目 (a)-1/(a)-2）
    #   ブラウザ側（machine.html / setting.html / index.html）はこれを見て、
    #   名簿に無い機種は「準備中」と表示する＝汎用URLで中身を見せない。
    print(f"生成完了: {generated} 機種 / machines/{{slug}}/index.html（うち本文プリレンダ {prerendered} 機種）")
    # ★★1機種も作れなければ成功にしない★★（Codex 11巡目 (b)-5）
    if generated == 0:
        print("★1機種も生成できませんでした（全機種が止まっています）★")
        return 1
    # ★★失敗した回では名簿を更新しない★★（Codex 12巡目 (a)-4）
    #   以前は「ゲートで止まらなかった集合」から名簿を作り、
    #   記事の読み込みに失敗した機種も名簿に残したまま非0終了していた。
    #   ＝古いページ＋その機種を許可する名簿、という食い違いが残る。
    if broken_details:
        print(f"★記事データが読めない機種があります: {broken_details}★")
        print("　この回は公開名簿を更新しません（古いページと食い違うため）")
        return 1

    return 0

def stale_pages(base=None, only=None) -> tuple:
    """★全機種のページを、いまのデータとコードから作り直した姿と比べる★（2026-11-10・洗い出し4回目）

    なぜ＝ページを作るコード（説明文など）を直しても、データが変わらない機種のページは作り直されず、
    検索結果・SNSカードの文だけ古いまま残った（新台29機種の「（公式確認）」）。
    → (古いページの slug の並び, 作れなかった機種の並び)。★書かない★（比べるだけ）。
    新台経路は publish_new_machine.render（最初に作ったのと同じ関数）、昔の機種は render_page。
    """
    import json as _js
    import publish_new_machine as _pub
    base = Path(base) if base else BASE
    rows = _js.loads((base / "assets" / "data" / "machines.json").read_text(encoding="utf-8"))
    tmpl = prepare_template((base / "machine.html").read_text(encoding="utf-8"))
    reasons = extract_pochipochi_reasons(tmpl)
    stale, broken = [], []
    for m in rows:
        s9 = m.get("slug")
        if only is not None and s9 not in only:
            continue                     # ★only＝その機種だけ比べる（grid_queue --done が1機種の照合に使う）★
        dp = base / "assets" / "data" / "machine-details" / f"{s9}.json"
        out = base / "machines" / str(s9) / "index.html"
        try:
            d = _js.loads(dp.read_text(encoding="utf-8")) if dp.is_file() else None
            if _pd.machine_class(m) in ("AUTO_INDEXABLE", "AUTO_PENDING"):
                h = _pub.render(s9, m, d)
            else:
                h = render_page(tmpl, m, d, reasons, True)
        except Exception as e:                           # noqa: BLE001
            broken.append(f"{s9}（{type(e).__name__}）")
            continue
        # ★関連機種の箱は伏せて比べる★（一覧で決まる・夜の新台公開を止めないため＝fill_related）
        if not out.is_file() or mask_related(out.read_text(encoding="utf-8")) != mask_related(h):
            stale.append(str(s9))
    return stale, broken


def check_pages() -> int:
    """★--check-pages★：古いページがあれば1（作り直し方を出す）・作れない機種があれば2"""
    stale, broken = stale_pages()
    if broken:
        print("★ページを作れない機種があります★: " + "・".join(broken[:10]))
        return 2
    if stale:
        print(f"★いまのデータとコードから作り直すと変わる機種ページが{len(stale)}件あります★: "
              + "・".join(stale[:10]) + (" ほか" if len(stale) > 10 else ""))
        print("  直し方: 昔の機種は python scripts/build_machine_pages.py --legacy --slug <slug>／"
              "新台は --rebuild-auto <slug>")
        return 1
    print("機種ページ: いまのデータとコードから作った姿と一致しています")
    return 0


if __name__ == "__main__":
    # ★終了コードを落とさない★（Codex 10巡目 (b)-2）
    #   main() が 1 を返しても、プロセスは 0 で終わっていた＝呼び出し側が失敗に気づけない
    import argparse as _ap
    _p = _ap.ArgumentParser()
    _p.add_argument("--preview", action="store_true",
                    help="公開されない写し（.preview-site/）にだけ書き出す")
    _p.add_argument("--slug", default=None,
                    help="--legacy と併用。その1機種だけ作り直す（既定は全機種）")
    _p.add_argument("--legacy", action="store_true",
                    help="いま公開中の旧形式ページを作り直す"
                         "（公開データは読まない）")
    _p.add_argument("--check-pages", action="store_true",
                    help="全機種のページが、いまのデータとコードから作った姿と一致するか（書かない）")
    _p.add_argument("--rebuild-auto", default=None, metavar="SLUG",
                    help="新台経路のページを1枚だけ描き直す"
                         "（公開中の誤りを消すため・区分とnoindexを確かめてから書く）")
    _a = _p.parse_args()
    # ★どんな壊れた入力でも traceback にしない★（Codex 閉鎖条件5・27巡目）
    import sys as _s9
    _s9.path.insert(0, str(BASE / "scripts"))
    import safe_json as _sj9
    try:
        if _a.check_pages:
            raise SystemExit(check_pages())
        if _a.rebuild_auto:
            if _a.preview or _a.legacy or _a.slug:
                print("★--rebuild-auto は他の指定と一緒には使えません★")
                raise SystemExit(1)
            raise SystemExit(_rebuild_auto(_a.rebuild_auto) or 0)
        raise SystemExit(main(_a.preview, _a.legacy, _a.slug) or 0)
    except SystemExit:
        raise
    except _sj9.SafeJsonError as _e:
        print(f"★入力データが読めません: {_e}★")
        print("  作業を中止しました（直してから再実行してください）")
        raise SystemExit(1)
    except Exception as _e:
        print(f"★想定外の失敗 {type(_e).__name__}: {_e}★")
        raise SystemExit(1)
