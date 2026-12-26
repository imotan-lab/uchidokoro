"""
レンダリング後DOMの全機種検査（Playwrightベース）

audit_site.py（静的解析）では捕まえられないJS実行後の表示異常を検出する。
本番URL（https://uchidokoro.com）に対してヘッドレスChromeでアクセスし、
各機種ページの最終DOMをチェックする。

使い方:
    python scripts/audit_render.py [--slug <slug>]         # 1機種だけ確認
    python scripts/audit_render.py [--limit N]             # 先頭N機種だけ確認
    python scripts/audit_render.py [--base-url <URL>]      # 検査先を差し替え（ローカル検査用。例: http://localhost:8000）
    python scripts/audit_render.py                         # 全機種を確認（機種数はmachines.jsonから動的）

実行時間: 約2分（全機種・1機種あたり約1秒）

ローカル検査（push前の事前DOMゲート・2026-07-16追加）:
    リポジトリルートで `python -m http.server 8000` を起動してから
    `python scripts/audit_render.py --base-url http://localhost:8000 --slug <新slug>`
    ※R4のcanonical期待値は --base-url に関係なく常に本番URL（プリレンダで焼き込まれる値のため）

チェック項目:
    R1. ページタイトルが「機種ページ | うちどころ。」のデフォルトのまま固まっていないか
    R2. h1（機種名）が「機種名」のままになっていないか
    R3. body内に '99999' が表示されていないか
    R4. canonical タグが本番URLの /machines/{slug}/ を指しているか
    R5. 設定狙い専用機種で「ゲーム数狙いには向きません」が表示されているか
    R6. fetchエラー（machines.json / machine-details）が発生していないか
    R7. JSコンソールエラー・途中で止まったプログラムの例外が無いか（検査で操作したあとも含む）
    R8. 機種名 h1 と machines.json のnameが一致するか
    R9. body内に '**' 記号が見える形で残っていないか（Markdown未解釈バグの検知）
    R10. セクションtitleが統一形と一致しているか（titleの揺れ検知）
    R11. ヘッダー行型テーブルのth数と各行td数の一致（settei表2セル固定バグの再発検知）
    R12. チェッカーと早見表のmode選択が双方向で同期するか（食い違った画面の再発検知）
    R12b. 早見表に無いmode（スルー・周期）選択中に、前のmodeの表が残らないか
    R0.  ページの描画が最後まで終わったか（machine.html が最後に付ける印を待つ）
    R19. 狙い目チェッカーに数値を入れたとき、判定の文が壊れていないか（undefined・NaN）
"""

from __future__ import annotations
import argparse
import json
import re
import sys
import time
from pathlib import Path

# Windows コンソール UTF-8
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

BASE = Path(__file__).resolve().parent.parent
PROD_URL = "https://uchidokoro.com"
SITE_URL = PROD_URL  # --base-url で上書き可（ローカル検査用）。R4のcanonical期待値は常にPROD_URL


def load_machines() -> list:
    return json.loads((BASE / "assets" / "data" / "machines.json").read_text(encoding="utf-8"))


def is_setting_only(machine: dict) -> bool:
    checker = machine.get("checker") or {}
    normal = checker.get("normal") or {}
    excellent = normal.get("excellent")
    return (
        machine.get("limit") in (None, 0)
        and isinstance(excellent, (int, float))
        and excellent >= 99999
    )


sys.path.insert(0, str(BASE / "scripts"))
from build_new_article import PENDING_TEXT   # noqa: E402  ★未確認の文言（正本）★
import html_check as _hc                     # noqa: E402
import page_decision as _pd                  # noqa: E402


def _load_detail(slug: str):
    """記事データ。★無い・壊れている場合は None（合格にしない）★

    （2026-08-04・Codex81回目の指摘3。空dictに変換していたので、
      読み込み失敗が「節が無いページ」として素通りしていた）
    """
    p_ = BASE / "assets" / "data" / "machine-details" / f"{slug}.json"
    try:
        got = json.loads(p_.read_text(encoding="utf-8"))
    except Exception:                     # noqa: BLE001
        return None
    return got if isinstance(got, dict) else None


def _sig_of(html: str) -> list:
    """描き直したHTMLのタグの並び（属性は見ない）。

    ★tbody は数えない★（2026-08-04・Codex81回目の指摘1。
      ブラウザは table の中に tbody を自動で足すので、
      文字列から数えた並びとは必ずズレる）
    """
    import re as _re
    return [t for t in _re.findall(r"<([a-z0-9]+)", html) if t != "tbody"]


# ★★DOMを木にするJS★★（2026-08-31・Codexの11回目）
#   ★実物の箱と、Pythonが描いた期待のHTMLを**同じ関数**で木にする★。
#   期待側もブラウザに読ませるので、tbody の自動挿入・実体参照・
#   属性の正規化が両側で同じになる。
#   ★見るもの★＝タグ名／class／href・colspan・rowspan・scope／
#     **その要素に直接ぶら下がる文字**／子の並び順。
#   ★空白だけの文字は落とす★（タグの間の改行や字下げは意味を持たない）。
#   ★空白の連なりは1つに詰めるだけ★（全部消すと「設定 1」と「設定1」が同じになる）。
TREE_FN = r"""
        const ATTRS = ['href', 'colspan', 'rowspan', 'scope'];
        const nodeTree = (el) => {
            const kids = [];
            el.childNodes.forEach(c => {
                if (c.nodeType === 3) {
                    const v = (c.nodeValue || '').replace(/\s+/g, ' ');
                    if (v.trim() !== '') kids.push(v);
                    return;
                }
                if (c.nodeType !== 1) return;
                kids.push(nodeTree(c));
            });
            const at = {};
            ATTRS.forEach(a => {
                if (el.hasAttribute(a)) at[a] = el.getAttribute(a);
            });
            return {
                tag: el.tagName.toLowerCase(),
                cls: el.getAttribute('class'),
                at: at,
                kids: kids,
            };
        };
"""

# ★期待するHTMLを、同じブラウザで木にするJS★
EXPECT_JS = r"""(htmls) => {""" + TREE_FN + r"""
        return htmls.map(h => {
            const d = document.createElement('div');
            d.innerHTML = h;
            if (d.children.length !== 1) return null;
            return nodeTree(d.firstElementChild);
        });
    }"""


def _bmp_for_test():
    """試験から本物の描画を呼ぶための入口（手作りの期待値を使わないため）。"""
    import build_machine_pages as _b
    return _b


def tree_problems(where: str, got, want) -> list:
    """2つの木を比べて、違うところを名指しする（同じなら空）。

    ★純関数★＝ブラウザ無しで試験できる（罠①を避ける）。
    """
    if got is None or want is None:
        return [f"{where}: 木を作れませんでした"]
    if not isinstance(got, dict) or not isinstance(want, dict):
        if got != want:
            return [f"{where}: 文字が違います（{got!r} / {want!r} のはず）"]
        return []
    out = []
    if got.get("tag") != want.get("tag"):
        return [f"{where}: タグが違います"
                f"（{got.get('tag')!r} / {want.get('tag')!r} のはず）"]
    if got.get("cls") != want.get("cls"):
        out.append(f"{where}<{got.get('tag')}>: class が違います"
                   f"（{got.get('cls')!r} / {want.get('cls')!r} のはず）")
    if (got.get("at") or {}) != (want.get("at") or {}):
        out.append(f"{where}<{got.get('tag')}>: 属性が違います"
                   f"（{got.get('at')!r} / {want.get('at')!r} のはず）")
    gk = got.get("kids") or []
    wk = want.get("kids") or []
    if len(gk) != len(wk):
        out.append(f"{where}<{got.get('tag')}>: 中身の数が違います"
                   f"（{len(gk)} / {len(wk)} のはず）")
        return out
    for i, (a, b) in enumerate(zip(gk, wk)):
        out += tree_problems(f"{where}<{got.get('tag')}>[{i}]", a, b)
    return out


# ★最終DOMから箱の情報を取り出すJS★（統合試験からも同じものを使う）
BOX_JS = r"""() => {""" + TREE_FN + r"""
        // ★隠し方は display だけではない★（2026-08-04・Codex81〜82回目）
        //   自分・祖先・**子孫**のどれで隠されても「見えていない」と扱う。
        //   clip-path は「何も切り取らない指定」を隠しと数えない（誤検知防止）。
        const noopClip = (v) => !v || v === 'none'
            || /^inset\(\s*0(px|%)?(\s+0(px|%)?){0,3}\s*\)$/.test(v);
        const hiddenSelf = (n) => {
            const st = getComputedStyle(n);
            return st.display === 'none' || st.visibility === 'hidden'
                || parseFloat(st.opacity || '1') < 0.05
                || !noopClip(st.clipPath)
                || (st.clip && st.clip !== 'auto');
        };
        const visible = (el) => {
            for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
                if (hiddenSelf(n)) return false;
            }
            const r = el.getBoundingClientRect();
            return el.offsetParent !== null && r.width >= 1 && r.height >= 1;
        };
        // ★見える文字は自分でたどって集める★
        //   innerText は opacity:0 / clip-path の文字を残すので、
        //   子を透明にするだけで検査を通せた（Codex82回目の指摘1）。
        const shownText = (node) => {
            let out = '';
            node.childNodes.forEach(c => {
                if (c.nodeType === 3) { out += c.nodeValue; return; }
                if (c.nodeType !== 1) return;
                if (['script', 'style', 'template'].includes(
                        c.tagName.toLowerCase())) return;
                if (c.hasAttribute('hidden')
                    || c.getAttribute('aria-hidden') === 'true') return;
                if (hiddenSelf(c)) return;
                out += shownText(c);
            });
            return out;
        };
        const out = [];
        document.querySelectorAll('#articleSections [data-section]').forEach(el => {
            const head = el.querySelector(':scope > h3.article-title');
            const sig = [el.tagName.toLowerCase()].concat(
                Array.from(el.querySelectorAll('*')).map(x => x.tagName.toLowerCase()));
            out.push({
                title: el.getAttribute('data-section'),
                pending: el.getAttribute('data-pending-section'),
                tag: el.tagName.toLowerCase(),
                has_cls: el.classList.contains('article-item'),
                shown: visible(el),
                heading: head ? (head.textContent || '') : null,
                sig: sig,
                text: shownText(el).replace(/\s+/g, ''),
                // ★木で比べるための情報★（2026-08-31・Codexの11回目）
                tree: nodeTree(el),
            });
        });
        return out;
    }"""


def judge_render(boxes: list, detail, expected: list | None = None) -> list[str]:
    """★記事データと最終DOMが同じか★（全機種・2026-08-31）

    （Codexの10回目の指摘2）
    ★これまで R13 は新台経路だけを見ていた★ので、旧形式120機種では
    「表が段落になる」「本文が欠ける」「表と本文の順番が変わる」といった
    **PythonとJSの食い違いを誰も比べていなかった**。
    ★要望③で旧形式にも表を入れる前に、ここを埋める。★

    ★新台固有の契約は見ない★（箱の並び・未確認の目印は R13 の担当）。
    """
    import build_machine_pages as _bmp
    if not isinstance(detail, dict):
        return []                          # 記事データが無い機種は対象外
    secs = [x for x in (detail.get("sections") or []) if isinstance(x, dict)]
    if not secs:
        return []
    got = [b.get("title") for b in boxes]
    want = [x.get("title") for x in secs]
    if got != want:
        return [f"R15: 最終DOMの箱が記事データと違います（{got} / {want} のはず）"]
    ngs = []
    for sec, b in zip(secs, boxes):
        title = sec.get("title")
        if not b.get("shown"):
            ngs.append(f"R15: 箱が読者に見えていません: {title}")
        if b.get("tag") != "div" or not b.get("has_cls"):
            ngs.append(f"R15: 箱の作りが違います: {title} <{b.get('tag')}>")
        if (b.get("heading") or "").strip() != title:
            ngs.append(f"R15: 箱の見出しが違います: {title}")
        rendered = _bmp.render_section(sec)
        if [x for x in (b.get("sig") or []) if x != "tbody"] != _sig_of(rendered):
            ngs.append(f"R15: 箱の中の作りが違います（表や段落が壊れています）: {title}")
        want_text = "".join(_hc.visible_text("<body>" + rendered + "</body>").split())
        if (b.get("text") or "") != want_text:
            ngs.append(f"R15: 箱の中身がデータと違います: {title}")
    # ★★木で比べる★★（2026-08-31・Codexの11回目）
    #   ★タグの並びと連結した文字だけでは足りない★＝
    #   `<th>A</th><td>B</td>` と `<th>AB</th><td></td>` が同じ判定になり、
    #   class・href・colspan の違いも見えない。
    #   期待するHTMLも同じブラウザで木にしてから比べる。
    if expected is not None:
        if len(expected) != len(secs):
            ngs.append("R15: 期待する木の数が節の数と違います")
        else:
            for sec, b, want in zip(secs, boxes, expected):
                for x in tree_problems("R15 " + str(sec.get("title")),
                                       b.get("tree"), want):
                    ngs.append(x)
    return ngs


# ★★R16が「採取して渡している」か★★（2026-09-11・Codexの指摘1）
#   ★純関数の試験だけでは、採取する行を外したことに気づけない★（罠③）。
#   ブラウザの道は試験から動かせないので、★書いてある形を見る★。
#   ここは「気づかずに外す」を止めるための綱であって、
#   動く証拠は R16 を実際に走らせた結果のほう。
R16_WIRING = (
    ('_roles[_k] = _got["roles"]', "狙い目の箱の印を採取していません"),
    ('_ceils[_k] = _got["ceil"]', "交換率ごとの天井を採取していません"),
    ('_labels[_k] = _got["label"]', "狙い目の箱の見出しを採取していません"),
    ("_ratelab[_k] = str(_r.get(\"label\") or \"\")",
     "交換率の呼び名を採取していません"),
    ("judge_rates(_shown, _want_rates, _ceil_before, _ceils,",
     "採取したものを判定へ渡していません"),
    ("_roles, _labels, _ratelab)", "印・見出し・呼び名を渡していません"),
)


def r16_wiring_problems(src: str | None = None) -> list:
    """採取して渡す形が残っているか（読むだけ）"""
    if src is None:
        import inspect as _i
        try:
            src = _i.getsource(_check_page)
        except Exception as e:                        # noqa: BLE001
            return ["R16の配線を読めません: %s" % type(e).__name__]
    return [why for needle, why in R16_WIRING if needle not in src]


def judge_rates(shown: dict, want: dict,
                ceil_before: list, ceils: dict,
                roles: dict, labels: dict, rate_labels: dict) -> list[str]:
    """★R16の判定★＝交換率を切り替えたあとの画面を、作った文と突き合わせる

    ★純関数にする理由★＝ブラウザの中に判定を書くと、
    この検査そのものを試験できない（この file の他の判定と同じ方針）。

    shown … {交換率の鍵: 画面に出ていた狙い目の文（出ていなければ None）}
    want  … {交換率の鍵: target_display が作った文}
    ceil_* … 天井の箱（切り替えの前後）
    """
    # ★★観測が欠けていることを「通す理由」にしない★★
    #   （2026-09-11・Codexの指摘1）＝直す前は
    #   　`roles`/`labels`/`ceils` を省略でき、`k in roles` の時だけ見ていた。
    #   ＝★採取する行を1つ外すと、その検査ごと消える★（罠③のR16版）。
    #   いまは「採れていない」こと自体を赤くする。
    ngs = []
    for k in sorted(want):
        w = want[k]
        if k not in shown:
            ngs.append(f"R16: 交換率 {k} のボタンがありません")
            continue
        # ★★期待文が無いことを「通す理由」にしない★★
        #   （2026-09-11・Codexの指摘4）＝交換率を持つ機種はもう移行済みなので、
        #   鍵が無い＝作れていない＝止める。★空文字は別扱い★（作った結果が空）。
        if w is None:
            ngs.append(f"R16: 交換率 {k} の狙い目の文が作られていません")
            continue
        got = shown[k]
        if got is None:
            ngs.append(f"R16: 交換率 {k} で狙い目の箱が出ていません")
        elif str(got).strip() != str(w).strip():
            ngs.append(f"R16: 交換率 {k} の狙い目が作った文と違います"
                       f"（画面『{got}』／作った文『{w}』）")
        # ★★所有権の印がちょうど1つ★★（2026-09-11・Codexの指摘5）＝
        #   値だけを見ていると、手書きの箱を先頭に置かれたときに
        #   そちらを読んで、本物が壊れていても気づかない。
        if k not in roles:
            ngs.append(f"R16: 交換率 {k} で狙い目の箱の印を数えていません")
        elif roles[k] != 1:
            ngs.append(f"R16: 交換率 {k} で狙い目の箱の印が {roles[k]} 個です")
        # ★見出しも交換率に合わせて変わること★
        #   ★完全一致で見る★（2026-09-11・Codexの指摘）＝
        #   部分一致だと「5.6枚狙い目ではない別の見出し」も通る。
        if k not in rate_labels:
            ngs.append(f"R16: 交換率 {k} の見出しの期待値がありません")
        elif k not in labels:
            ngs.append(f"R16: 交換率 {k} の見出しを読んでいません")
        else:
            want_lab = "%s狙い目" % rate_labels[k]
            if str(labels[k] or "").strip() != want_lab:
                ngs.append(f"R16: 交換率 {k} の見出しが追いついていません"
                           f"（画面『{labels[k]}』／『{want_lab}』のはず）")
        # ★★天井は「切り替えた直後ごと」に見る★★（同・指摘3）＝
        #   前後だけだと、途中の交換率で壊れて最後に戻れば気づかない。
        if k not in ceils:
            ngs.append(f"R16: 交換率 {k} で天井の箱を読んでいません")
        elif ceils[k] != ceil_before:
            ngs.append(f"R16: 交換率 {k} へ切り替えると天井の箱が変わります"
                       f"（{ceil_before} → {ceils[k]}）")
    return ngs


def judge_boxes(boxes: list, detail) -> list[str]:
    """最終DOMの箱が契約どおりか（★ブラウザ無しで試験できる★）。

    ★この関数に来るのは新台経路の機種だけ★（呼ぶ側で絞る）。
    したがって**記事データが無い・空・契約と違う**のは、
    対象外ではなく**不合格**として扱う（Codex81回目の指摘3）。
    """
    import build_machine_pages as _bmp
    import build_new_article as _ba
    # ★並びは build_new_article に聞く★（2026-08-12・依頼160のP0-5）
    want = _ba.expected_titles(detail)
    if not isinstance(detail, dict):
        return ["R13: 記事データを読めません（新台経路のページなのに中身が無い）"]
    # ★箱だけの骨組み（本文が空）も止める★（Codex82回目の指摘2）
    bad = _ba.article_contract_problems(detail)
    if bad:
        return ["R13: " + x for x in bad]
    secs = [x for x in (detail.get("sections") or []) if isinstance(x, dict)]
    got = [b.get("title") for b in boxes]
    if got != want:
        return [f"R13: 最終DOMの箱がデータと違います（{got} / {want} のはず）"]
    ngs = []
    for sec, b in zip(secs, boxes):
        title = sec.get("title")
        if not b.get("shown"):
            ngs.append(f"R13: 箱が読者に見えていません: {title}")
        if b.get("tag") != "div" or not b.get("has_cls"):
            ngs.append(f"R13: 箱の作りが違います: {title} <{b.get('tag')}>")
        if (b.get("heading") or "").strip() != title:
            ngs.append(f"R13: 箱の見出しが違います: {title}")
        rendered = _bmp.render_section(sec)
        if [x for x in (b.get("sig") or []) if x != "tbody"] != _sig_of(rendered):
            ngs.append(f"R13: 箱の中の作りが違います（表や段落が壊れています）: {title}")
        want_text = "".join(_hc.visible_text("<body>" + rendered + "</body>").split())
        if (b.get("text") or "") != want_text:
            ngs.append(f"R13: 箱の中身がデータと違います: {title}")
        # ★新旧どちらの文言でも未確認★（2026-08-12・依頼160のP2-7）
        if _ba.is_pending_body(sec.get("body")) and b.get("pending") != title:
            ngs.append(f"R13: 未確認の箱に目印がありません: {title}")
        if not _ba.is_pending_body(sec.get("body")) and b.get("pending"):
            ngs.append(f"R13: 中身がある箱に未確認の目印が付いています: {title}")
    return ngs


# ★最終DOMから目次表を取り出すJS★（2026-08-31・台帳#523）
#   ★見え方の判定は BOX_JS と同じ厳しさにする★＝display だけを見ると
#   opacity:0 / visibility:hidden / clip-path で消したものを見逃す。
TOC_JS = r"""() => {
        const noopClip = (v) => !v || v === 'none'
            || /^inset\(\s*0(px|%)?(\s+0(px|%)?){0,3}\s*\)$/.test(v);
        const hiddenSelf = (n) => {
            const st = getComputedStyle(n);
            return st.display === 'none' || st.visibility === 'hidden'
                || parseFloat(st.opacity || '1') < 0.05
                || !noopClip(st.clipPath)
                || (st.clip && st.clip !== 'auto');
        };
        const visible = (el) => {
            for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
                if (hiddenSelf(n)) return false;
            }
            const r = el.getBoundingClientRect();
            return el.offsetParent !== null && r.width >= 1 && r.height >= 1;
        };
        const block = document.getElementById('tocBlock');
        const items = Array.from(document.querySelectorAll('#tocList .toc-item'));
        return {
            block_shown: block ? visible(block) : false,
            here: location.href.split('#')[0],
            items: items.map(a => {
                // ★★属性ではなく「解決後のURL」を見る★★（2026-08-31）
                //   このページには <base href="/"> があるので、
                //   `#sec1` だけだと **サイトのトップ**へ解決される。
                //   ★属性だけ見ていたので、トップへ飛ぶ目次を合格にしていた★。
                const abs = a.href || '';
                const cut = abs.indexOf('#');
                const doc = cut < 0 ? abs : abs.slice(0, cut);
                const id = cut < 0 ? '' : abs.slice(cut + 1);
                const t = id ? document.getElementById(id) : null;
                return {label: (a.textContent || '').trim(), id: id,
                        doc: doc,
                        exists: !!t, shown: t ? visible(t) : false};
            }),
        };
    }"""


RENDER_WAIT_MS = 8000


def wait_rendered(page, timeout_ms: int = RENDER_WAIT_MS) -> bool:
    """★ページの描画が最後まで終わるのを待つ★（終わった印＝<html data-rendered="1">）。終われば True。"""
    try:
        page.wait_for_function(
            "() => document.documentElement.getAttribute('data-rendered') === '1'",
            timeout=timeout_ms)
        return True
    except Exception:                     # noqa: BLE001
        return False


BROKEN_TEXT_RE = re.compile(r"undefined|NaN|\[object |null")
# ↑★語の境目（\b）は使わない★＝日本語の字も「語の字」なので「目安はnullG〜」に当たらない（代役の指摘・2026-12-25）

CHECKER_TEXTS_JS = r"""() => {
  const vis = (el) => !!el && !el.closest('.is-hidden') && el.getClientRects().length > 0;
  const gi = document.getElementById('gameInput');
  const out = {visible: vis(document.getElementById('checkerBlock')) && vis(gi), texts: []};
  if (!out.visible) return out;
  const res = () => (document.querySelector('#checkerResult .result-text')?.textContent || '').trim();
  const radios = Array.from(document.querySelectorAll('input[name="mode"]'));
  const keep = radios.find(r => r.checked);
  for (const r of (radios.length ? radios : [null])) {
    if (r) { r.checked = true; r.dispatchEvent(new Event('change', {bubbles: true})); }
    for (const v of [1, 300]) {
      const rt = document.querySelector('#checkerResult .result-text');
      if (rt) rt.textContent = '';   // 判定が途中で落ちたら、前の欄の文が残らず「空」として見つかる
      gi.value = String(v);
      gi.dispatchEvent(new Event('input', {bubbles: true}));
      out.texts.push({mode: r ? r.value : '', value: v, text: res(),
                      note: (document.getElementById('checkerNote')?.textContent || '').trim()});
    }
  }
  if (keep) { keep.checked = true; keep.dispatchEvent(new Event('change', {bubbles: true})); }
  gi.value = '';
  gi.dispatchEvent(new Event('input', {bubbles: true}));
  return out;
}"""


def judge_checker_texts(got) -> list:
    """★R19：狙い目チェッカーに数値を入れたとき、判定の文が壊れていないか★（2026-12-25・純関数）

    ★なぜ★＝チェッカーのデータが無い機種で入力欄だけが出て、数値を入れると
    「目安はundefinedG〜」と表示していた（昔の機種5台・運営者の総点検で見つけた）。
    見るもの＝見えている入力欄に、全部の欄で数値を入れた結果の文と注記。
    got = {"visible": 入力欄が見えているか, "texts": [{"mode","value","text","note"}]}
    """
    if not isinstance(got, dict):
        return ["R19: 狙い目チェッカーの表示を読み取れません"]
    if not got.get("visible"):
        return []
    rows = got.get("texts")
    if not isinstance(rows, list) or not rows:
        return ["R19: 入力欄が見えているのに、判定の文を1つも読み取れません"]
    out = []
    for r in rows:
        if not isinstance(r, dict):
            out.append("R19: 判定の文の読み取りが壊れています")
            continue
        for part in ("text", "note"):
            t = str(r.get(part) or "")
            if BROKEN_TEXT_RE.search(t):
                out.append(f"R19: 狙い目チェッカー（{r.get('mode') or '欄なし'}・{r.get('value')}）の"
                           f"{'判定' if part == 'text' else '注記'}が壊れています: 『{t[:60]}』")
        if not str(r.get("text") or "").strip():
            out.append(f"R19: 狙い目チェッカー（{r.get('mode') or '欄なし'}・{r.get('value')}）の判定が空です")
    return out


def expected_toc(machine: dict, detail, pochi_reasons: dict) -> list:
    """★目次に並ぶはずのラベル★（ページのDOMを一切見ずに決める）

    （2026-08-31・Codexの指摘P2。★罠⑦＝期待値を検査対象そのものから作る★）
      直す前の通し確認は、節の期待値を `#articleSections` から取っていたので、
      **目次と本文が同じように壊れたら合格**した
      （JSが1節落とせば、目次からも消えて一致してしまう）。

    ここで見るもの:
      節         … `machine-details/{slug}.json` の sections[].title
      道具の有無 … 機種の区分（新台経路・preview は道具が隠れる）
      ポチポチくん … ひな型の名簿（`extract_pochipochi_reasons`）
    """
    cls = _pd.machine_class(machine)          # ★壊れた判定書は例外で止まる★
    is_auto = cls in ("AUTO_INDEXABLE", "AUTO_PENDING")
    # ★★新台は「指紋がそろっているか」で決める★★（2026-10-04・target_projection.synced の1か所）
    import target_projection as _tp14
    hide_tools = cls == "LEGACY_PREVIEW" or (is_auto and not _tp14.synced(machine, detail))
    # ★ポチポチくんを使えるかは build_machine_pages.pochipochi_state の1か所★
    #   （2AIの控えに表があれば新台でも使える／無ければ新台・preview は無効）
    import build_machine_pages as _bmp_ps
    hide_pochi = not _bmp_ps.pochipochi_state(machine, pochi_reasons)[0]
    out = []
    if not hide_tools:
        # ★箱が出るかは build_machine_pages の決まりの1か所★（2026-12-25）＝
        #   チェッカーのデータが無い機種はチェッカーの箱を、出す箱が無い機種は早見表の枠を出さない
        if _bmp_ps.has_checker_data(machine):
            out.append("狙い目チェッカー")
        if _bmp_ps.summary_boxes_of(machine, detail):
            out.append("狙い目早見表")
    out.append("基本情報")
    for sec in ((detail or {}).get("sections") or []):
        if not isinstance(sec, dict):
            continue
        title = str(sec.get("title") or "").strip()
        if title:
            out.append(title)
    if not hide_pochi:
        out.append("ポチポチくん")
    return out


def _raises(fn) -> bool:
    """★例外で止まることを試験する小道具★（黙って通していないか）。"""
    try:
        fn()
    except Exception:                     # noqa: BLE001
        return True
    return False


EV_TARGET_HEADS = ("判定", "狙い目比")


def judge_auto_ev(is_auto: bool, views) -> list:
    """★R17：新台ページの期待値早見表に、狙い目から作る判定・比較が出ていないか★（2026-10-04）

    ★なぜ★＝新台の記事の「当サイトの狙い目」は未確認のままなので、2AIがチェッカーに線を
    入れると、同じページで「未確認」と「○ 目安以上」が並んで食い違っていた（Codex review221）。
    ★見るのは見出しの文字だけではない★（代役の指摘）＝帯の表は見出しが「判定」だけで、
    行に判定の印（ev-row-*）が付く。★早見表のモードを全部切り替えた姿★を受け取る。
    views = [{"mode": 欄, "heads": [見出し], "judged": 判定の印の付いた行の数, "notes": 注記}]
    """
    if not is_auto:
        return []
    out = []
    for v in (views or []):
        if not isinstance(v, dict):
            continue
        bad = [h for h in (v.get("heads") or []) if any(w in str(h) for w in EV_TARGET_HEADS)]
        if bad or int(v.get("judged") or 0) > 0 or "狙い目比" in str(v.get("notes") or ""):
            out.append(f"R17: 新台ページの期待値早見表（{v.get('mode')}）に、狙い目から作る判定・比較が"
                       f"出ています: 見出し={'・'.join(bad) or 'なし'} / 判定の行={v.get('judged')}")
    return out


EV_VIEWS_JS = r"""() => {
  const out = [];
  const grab = (mode) => ({
    mode,
    heads: Array.from(document.querySelectorAll('#evTable th')).map(e => e.textContent.trim()),
    judged: document.querySelectorAll('#evTable tr.ev-row-ok, #evTable tr.ev-row-ng, #evTable tr.ev-row-wait, #evTable tr.ev-row-great').length,
    notes: (document.getElementById('evTableNote') || {}).textContent || ''
  });
  const radios = Array.from(document.querySelectorAll('input[name="evMode"]'));
  if (!radios.length) { out.push(grab('（切替なし）')); return out; }
  for (const r of radios) {
    r.checked = true;
    r.dispatchEvent(new Event('change', { bubbles: true }));
    out.push(grab(r.value));
  }
  return out;
}"""


def judge_toc(toc: dict, want: list) -> list[str]:
    """目次表が契約どおりか（★ブラウザ無しで試験できる純関数★）。"""
    ngs: list[str] = []
    if not isinstance(toc, dict):
        return ["R14: 目次を読み取れません"]
    items = toc.get("items") or []
    got = [x.get("label") for x in items]
    if len(want) < 2:
        # ★1つ以下なら目次にならないので出さない★（ひな型の決まりと対）
        if toc.get("block_shown"):
            ngs.append(f"R14: 目次に出すものが{len(want)}件なのに目次が出ています")
        return ngs
    if not toc.get("block_shown"):
        return [f"R14: 目次が読者に見えていません（{want} が出るはず）"]
    if got != want:
        return [f"R14: 目次の中身が違います（{got} / {want} のはず）"]
    here = str(toc.get("here") or "")
    for it in items:
        # ★★同じページの中へ飛ぶか★★（2026-08-31・運営者が見つけた不具合）
        #   `<base href="/">` があると `#id` だけのリンクは
        #   ★サイトのトップへ解決される★。属性だけ見ていたので通っていた。
        if here and str(it.get("doc") or "") != here:
            ngs.append(f"R14: 目次を押すと別のページへ行きます: "
                       f"{it.get('label')} -> {it.get('doc')}")
            continue
        if not it.get("exists"):
            ngs.append(f"R14: 飛び先がありません: {it.get('label')}"
                       f" -> #{it.get('id')}")
        elif not it.get("shown"):
            ngs.append(f"R14: 飛び先が読者に見えていません: {it.get('label')}")
    return ngs


# よそのプログラム（計測・広告）の既知の騒ぎ
_NOISE_JS = ("adsbygoogle", "googletagmanager")


def judge_page_errors(errors: list) -> list[str]:
    """★R7★ ページで起きたエラーを報告の形にする（同じ文は1回・最大3件）"""
    return [f"R7: {e[:160]}" for e in list(dict.fromkeys(errors))[:3]]


def check_one(page, machine: dict) -> list[str]:
    """1機種の検査。★検査の最初から最後まで、ページで起きたエラーを集める★

    （2026-12-26）直す前は console.error だけを、しかも途中で1回だけ読んでいた＝
      捕まえられていない例外（pageerror）と、交換率・モードを切り替えたあとのエラーを見落とし、
      描画が止まった（R0）ときも原因の例外を言わなかった。
    """
    errors: list[str] = []

    def on_console(msg):
        if msg.type == "error" and not any(
                k in msg.text for k in _NOISE_JS + ("Failed to load resource",)):
            errors.append(f"console.error: {msg.text}")

    def on_pageerror(exc):
        where = f"{exc} {getattr(exc, 'stack', '') or ''}"
        if not any(k in where for k in _NOISE_JS):
            errors.append(f"プログラムの例外: {exc}")

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)
    try:
        ngs = _check_page(page, machine)
    finally:                              # ページは全機種で使い回す＝前の機種の聞き手を残さない
        page.remove_listener("console", on_console)
        page.remove_listener("pageerror", on_pageerror)
    return ngs + judge_page_errors(errors)


def _check_page(page, machine: dict) -> list[str]:
    """1機種のレンダリング検査の中身。NGメッセージのリストを返す。"""
    slug = machine["slug"]
    detail = _load_detail(slug)
    url = f"{SITE_URL}/machines/{slug}/"
    ngs: list[str] = []

    try:
        page.goto(url, wait_until="domcontentloaded", timeout=15000)
    except Exception as e:
        ngs.append(f"[goto失敗] {url}: {e}")
        return ngs

    # meta-auto.js の fetch + DOM更新を待つ（h1が機種名に変わるか、最大3秒）
    try:
        page.wait_for_function(
            """() => {
                const h1 = document.querySelector('#machineTitle');
                return h1 && h1.textContent && h1.textContent !== '機種名';
            }""",
            timeout=3000,
        )
    except Exception:
        pass  # タイムアウトしてもチェックは継続（R2でNG出る）
    # ★描画が最後まで終わった印を待つ★（2026-12-25）＝machine.html が最後に付ける data-rendered。
    #   直す前は0.5秒の決め打ちで、混んだ朝に描画の途中を読んで R5・R14 が見せかけの赤になっていた
    #   （12/23〜12/25 に3日続けて）。印が出なければ描画が途中で止まっている＝それ自体を赤にする。
    rendered = wait_rendered(page)
    if not rendered:
        ngs.append("R0: ページの描画が最後まで終わりませんでした"
                   f"（{RENDER_WAIT_MS // 1000}秒待っても描画完了の印が出ません）")
        return ngs                        # 描画の途中の姿を読んだ赤を並べない（原因はこの1行）
    # 残りのレンダリング安定化（最終更新の日付など、あとから届くもの）
    page.wait_for_timeout(300)

    # R1: タイトル
    title = page.title()
    if title.strip() in ("機種ページ | うちどころ。", "", "機種ページ"):
        ngs.append(f"R1: タイトルがデフォルトのまま固まってる ('{title}')")

    # R2: h1
    h1_text = page.evaluate("() => document.querySelector('#machineTitle')?.textContent || ''").strip()
    if h1_text == "機種名" or h1_text == "":
        ngs.append(f"R2: 機種名h1が未更新 ('{h1_text}')")

    # R8: machines.json の name と一致
    expected_name = machine["name"]
    if h1_text and h1_text != expected_name:
        ngs.append(f"R8: h1='{h1_text}' vs machines.json name='{expected_name}'")

    # R3: body内に99999が表示されていないか
    body_text = page.evaluate("() => document.body.innerText")
    if "99999" in body_text:
        # 周辺を抜粋
        idx = body_text.find("99999")
        snippet = body_text[max(0, idx - 30):idx + 40].replace("\n", " ")
        ngs.append(f"R3: body内に '99999' を検出 (周辺: ...{snippet}...)")

    # R4: canonical（期待値はローカル検査でも常に本番URL＝プリレンダで焼き込まれる値）
    canonical = page.evaluate("() => document.querySelector('link[rel=\"canonical\"]')?.href || ''")
    expected_canon = f"{PROD_URL}/machines/{slug}/"
    if canonical != expected_canon:
        ngs.append(f"R4: canonical='{canonical}' (期待値: {expected_canon})")

    # R5: 設定狙い専用機種の表示
    if is_setting_only(machine):
        result_text = page.evaluate("() => document.querySelector('.checker-result .result-text')?.textContent || ''").strip()
        if "向きません" not in result_text and "設定狙い" not in result_text:
            ngs.append(f"R5: 設定狙い専用機種なのに案内表示が誤り ('{result_text}')")

    # R6: fetch関連のエラー（machines.json/machine-details）
    # → ネットワークエラーは page.goto 時の networkidle で大体検出されるが念のため
    # 既に R2/R8 で h1 が機種名になっているか確認しているので、fetch失敗時はそこで検出される

    # R9: body内に '**' 記号がレンダリング後に残っていないか
    # （Markdown解釈で <strong> 化されているはず）
    if "**" in body_text:
        idx = body_text.find("**")
        snippet = body_text[max(0, idx - 20):idx + 30].replace("\n", " ")
        ngs.append(f"R9: body内に '**' 記号を検出 (Markdown未解釈の可能性・周辺: ...{snippet}...)")

    # R10: 既に統一されているはずの旧titleが残っていないか（揺れ検知）
    # normalize_sections.py の TITLE_RENAME マッピングと同期
    deprecated_titles = {
        "ヤメ時", "やめどき", "リセット・ヤメ時",
        "立ち回りメモ",
        "朝一 リセット情報", "リセット狙い", "リセット恩恵",
        "判明しているスペック",
        "狙い目・ヤメ時", "狙い目の目安", "狙い目",
    }
    titles = page.evaluate("""() => Array.from(document.querySelectorAll('.article-title')).map(e => e.textContent.trim())""")
    for t in titles:
        if t in deprecated_titles:
            ngs.append(f"R10: 統一前の旧title残留: '{t}' → 正規化スクリプト実行が必要")

    # R11: 全tableで見出しth数と各行のtd数が一致しているか
    # （2026-07-13外部レビュー: settei表レンダラーが2セル固定で4列表のREG・合算列が消えていた事故の再発検知）
    bad_tables = page.evaluate("""() => {
        const out = [];
        document.querySelectorAll('table').forEach((tbl, ti) => {
            const firstTr = tbl.querySelector('tr');
            if (!firstTr) return;
            const headTh = firstTr.querySelectorAll('th').length;
            // 対象は「先頭行が全thのヘッダー行型」テーブルのみ（info-table等の行見出し型は対象外）
            if (headTh < 2 || firstTr.querySelectorAll('td').length) return;
            Array.from(tbl.querySelectorAll('tr')).forEach((tr, ri) => {
                if (ri === 0 || tr.querySelectorAll('th').length) return;
                const tds = tr.querySelectorAll('td').length;
                if (tds && tds !== headTh) out.push(`table${ti} 行${ri}: th${headTh}列に対しtd${tds}セル`);
            });
        });
        return out.slice(0, 3);
    }""")
    for b in bad_tables:
        ngs.append(f"R11: 表の列数不整合: {b}")

    # R13: 記事の箱が、読者の見る最終DOMでも契約どおりか
    #   （2026-08-04・Codex79〜80回目。ページはJSで箱を作り直すので、
    #     静的HTMLの契約が最終DOMまで保たれているかを別に確かめる）
    #   ★判定は judge_boxes()（純関数）に置く★＝ブラウザ無しで試験できる
    boxes = page.evaluate(BOX_JS)
    # ★契約は新台経路（page-decision/v1）だけ★（既存120機種は従来の作り）
    try:
        _is_auto = _pd.machine_class(machine) in ("AUTO_INDEXABLE",
                                                  "AUTO_PENDING")
    except Exception as e:                # noqa: BLE001
        ngs.append(f"R13: 機種の区分を判定できません: {e}")
        _is_auto = False
    # R15: 記事データと最終DOMが同じか（★全機種★・2026-08-31）
    #   ★旧形式では誰も比べていなかった★（R13は新台経路だけ）
    # ★期待するHTMLも同じブラウザに読ませて木にする★（Codexの11回目）
    _want_trees = None
    if isinstance(detail, dict):
        import build_machine_pages as _bmp2
        _secs = [x for x in (detail.get("sections") or [])
                 if isinstance(x, dict)]
        if _secs:
            _want_trees = page.evaluate(
                EXPECT_JS, [_bmp2.render_section(x) for x in _secs])
    ngs += judge_render(boxes, detail, _want_trees)
    if _is_auto:
        ngs += judge_boxes(boxes, detail)

    # R14: 目次表が、独立に決めた期待値と一致するか（2026-08-31・台帳#523）
    #   ★期待値はページのDOMから作らない★（Codexの指摘P2・罠⑦）
    try:
        import build_machine_pages as _bmp14
        with open(BASE / "machine.html", encoding="utf-8") as _f14:
            _pochi14 = _bmp14.extract_pochipochi_reasons(_f14.read())
        _want14 = expected_toc(machine, detail, _pochi14)
    except Exception as e:                # noqa: BLE001
        ngs.append(f"R14: 目次の期待値を作れません: {type(e).__name__}: {e}")
    else:
        ngs += judge_toc(page.evaluate(TOC_JS), _want14)

    # R17: 新台ページの期待値早見表に、狙い目から作る判定・比較が出ていないか（2026-10-04）
    #   ★早見表のモードを全部切り替えて見る★（最初のモードだけだと2番目以降を見落とす）
    if _is_auto:
        import target_projection as _tp17
        ngs += judge_auto_ev(not _tp17.synced(machine, detail), page.evaluate(EV_VIEWS_JS))


    # ★★R16: 交換率を実際に切り替えて、狙い目の箱を照合する★★
    #   （2026-09-11・Codexの指摘）＝
    #   ★直す前は、切り替えたあとの画面を誰も見ていなかった★。
    #   狙い目の文は `target_display.py` が作って `strategyByRate` に入れる。
    #   画面がそれをそのまま出しているか（古い予備生成器へ落ちていないか）を
    #   ★本物のブラウザで、全部の交換率について確かめる★。
    #   ★天井の箱に触っていないことも見る★＝
    #   「リセット天井」が狙い目で上書きされて消えていた（実測5機種）。
    _rates = ((machine.get("checker") or {}).get("exchangeRates")
              if isinstance(machine.get("checker"), dict) else None)
    _sbr = machine.get("strategyByRate")
    if isinstance(_rates, list) and _rates:
        _ceil_before = page.evaluate(
            """() => Array.from(document.querySelectorAll('.s-label'))
                 .filter(e => /天井/.test(e.textContent))
                 .map(e => e.textContent + '=' +
                      (e.nextElementSibling ? e.nextElementSibling.textContent : ''))""")
        _shown, _ceils, _roles, _labels, _ratelab = {}, {}, {}, {}, {}
        for _r in _rates:
            if not isinstance(_r, dict) or not _r.get("key"):
                continue
            _k = str(_r["key"])
            # ★見た目を隠したラジオなので、クリックでは待ち続ける★
            #   （実測＝2件目以降が必ず時間切れになった）。
            #   ★本番と同じ道で切り替える★＝change の合図を起こす
            #   （ページ側は change を待っている）。
            _ok = page.evaluate(
                """(k) => {
                  const el = document.getElementById('rate_' + k);
                  if (!el) return false;
                  el.checked = true;
                  el.dispatchEvent(new Event('change', {bubbles: true}));
                  return true;
                }""", _k)
            if not _ok:
                continue                  # 鍵を入れない＝「ボタンが無い」
            _got = page.evaluate(
                """() => {
                  const all = Array.from(
                    document.querySelectorAll('.s-label'));
                  const roled = all.filter(e => e.dataset.role === 'target');
                  const l = roled.length ? roled[0]
                    : all.find(e => /狙い目/.test(e.textContent)
                                    && !/天井/.test(e.textContent));
                  return {
                    value: l && l.nextElementSibling
                      ? l.nextElementSibling.textContent : null,
                    label: l ? l.textContent : null,
                    roles: roled.length,
                    ceil: all.filter(e => /天井/.test(e.textContent))
                      .map(e => e.textContent + '=' +
                           (e.nextElementSibling
                             ? e.nextElementSibling.textContent : ''))
                  };
                }""")
            _shown[_k] = _got["value"]
            _labels[_k] = _got["label"]
            _roles[_k] = _got["roles"]
            _ceils[_k] = _got["ceil"]
            _ratelab[_k] = str(_r.get("label") or "")
        _want_rates = {str(r["key"]): (_sbr or {}).get(str(r["key"]))
                       for r in _rates
                       if isinstance(r, dict) and r.get("key")}
        ngs += judge_rates(_shown, _want_rates, _ceil_before, _ceils,
                           _roles, _labels, _ratelab)

    # R12: チェッカーと早見表のmode選択が同期しているか
    #   （2026-07-27 Codex閉鎖確認 #2: 別々に持っていたため
    #     「チェッカーはリセット・早見表は通常」という食い違った画面になっていた）
    modes = page.eval_on_selector_all(
        'input[name="mode"]', "els=>els.map(e=>e.value)")
    ev_modes = page.eval_on_selector_all(
        'input[name="evMode"]', "els=>els.map(e=>e.value)")
    common = [m for m in modes if m in ev_modes]
    # ★★チェッカーが隠れているページでは R12/R12b を当てない★★（2026-10-04）＝
    #   新台ページはチェッカーを隠す（R14 が「隠れていること」を独立に確かめる）。
    #   隠れた切替を押しに行って30秒待ち、時間切れを「同期の失敗」と報告していた（pw_10543）。
    _ck_hidden = bool(page.evaluate(
        "() => { const b = document.getElementById('checkerBlock');"
        " return !b || b.classList.contains('is-hidden'); }"))
    if len(common) >= 2 and not _ck_hidden:
        try:
            page.click(f'label[for="mode_{common[1]}"]')
            page.wait_for_timeout(120)
            now = page.eval_on_selector('input[name="evMode"]:checked', "e=>e.value")
            if now != common[1]:
                ngs.append(f"R12: チェッカーで {common[1]} を選んでも早見表が {now} のまま")
            page.click(f'label[for="evmode_{common[0]}"]')
            page.wait_for_timeout(120)
            now2 = page.eval_on_selector('input[name="mode"]:checked', "e=>e.value")
            if now2 != common[0]:
                ngs.append(f"R12: 早見表で {common[0]} を選んでもチェッカーが {now2} のまま")
        except Exception as e:                       # 操作できない形なら検査自体を失敗にする
            ngs.append(f"R12: mode同期の検査に失敗: {type(e).__name__}")

    # R12b: 早見表に無いmode（スルー・周期）を選んだら、古いmodeの表が残らないこと
    #   （2026-07-27 Codex閉鎖確認2回目: 同期の例外経路が抜けていた）
    only_checker = [m for m in modes if m not in ev_modes]
    if only_checker and ev_modes and not _ck_hidden:
        try:
            page.click(f'label[for="mode_{only_checker[0]}"]')
            page.wait_for_timeout(120)
            shown = page.evaluate(
                """() => {const b=document.getElementById('evTableBlock');
                   if(!b) return false;
                   const st=getComputedStyle(b);
                   return st.display!=='none' && st.visibility!=='hidden';}""")
            if shown:
                ngs.append(f"R12b: {only_checker[0]} を選んでも早見表が出たまま"
                           f"（前のmodeの表が残る）")
            # 通常modeへ戻したら復帰すること
            page.click(f'label[for="mode_{ev_modes[0]}"]')
            page.wait_for_timeout(120)
            back = page.evaluate(
                """() => {const b=document.getElementById('evTableBlock');
                   if(!b) return false;
                   const st=getComputedStyle(b);
                   return st.display!=='none' && st.visibility!=='hidden';}""")
            if not back:
                ngs.append(f"R12b: {ev_modes[0]} へ戻しても早見表が復帰しない")
            now3 = page.eval_on_selector('input[name="evMode"]:checked', "e=>e.value")                 if len(ev_modes) > 1 else ev_modes[0]
            if now3 != ev_modes[0]:
                ngs.append(f"R12b: 戻したあとの早見表modeが {now3}（期待 {ev_modes[0]}）")
        except Exception as e:
            ngs.append(f"R12b: 検査に失敗: {type(e).__name__}")

    # ★★R19：狙い目チェッカーに数値を入れたとき、判定の文が壊れていないか★★（2026-12-25）
    try:
        ngs += judge_checker_texts(page.evaluate(CHECKER_TEXTS_JS))
    except Exception as e:                # noqa: BLE001
        ngs.append(f"R19: 検査に失敗: {type(e).__name__}")

    # ★★R18：スマホの幅で横にはみ出していないか★★（2026-11-25・運営者＝東京喰種のページが390pxの画面で470pxに広がっていた）
    ngs += check_phone_width(page)
    return ngs


# ★R18 で測るスマホの幅★（iPhone の標準と、狭い Android）
PHONE_WIDTHS = (390, 360)
OVERFLOW_JS = """() => {
  const W = document.documentElement.clientWidth;
  const sw = document.documentElement.scrollWidth;
  const bad = [];
  for (const e of document.querySelectorAll('body *')) {
    const r = e.getBoundingClientRect();
    if (!r.width || r.right <= W + 1) continue;
    const p = e.parentElement;
    if (p && p.getBoundingClientRect().right > W + 1) continue;   // いちばん外側のはみ出しだけ
    const cls = (typeof e.className === 'string' && e.className) ? '.' + e.className.split(' ')[0] : '';
    bad.push(e.tagName + cls + '「' + (e.innerText || '').replace(/\\s+/g, ' ').slice(0, 24) + '」');
  }
  return {W: W, sw: sw, bad: bad.slice(0, 3)};
}"""


def judge_phone_width(width: int, got) -> list:
    """★純関数★ ページ全体の横幅が画面の幅を超えていれば NG（欄の中だけで横に送れる表は数えない）"""
    if not isinstance(got, dict) or not isinstance(got.get("sw"), (int, float)) \
            or not isinstance(got.get("W"), (int, float)):
        return [f"R18: スマホの幅（{width}px）で横幅を測れません"]
    if got["sw"] > got["W"] + 1:
        return [f"R18: スマホの幅（{width}px）でページが横にはみ出しています（{int(got['sw'])}px）"
                f": {' / '.join(got.get('bad') or []) or '（どの要素か特定できず）'}"]
    return []


def check_phone_width(page) -> list:
    """★R18★ 画面をスマホの幅にして測り、終わったら元の幅に戻す"""
    ngs = []
    before = page.viewport_size or {"width": 1280, "height": 720}
    try:
        for w in PHONE_WIDTHS:
            page.set_viewport_size({"width": w, "height": 844})
            page.wait_for_timeout(150)
            ngs += judge_phone_width(w, page.evaluate(OVERFLOW_JS))
    except Exception as e:                # noqa: BLE001
        ngs.append(f"R18: 検査に失敗: {type(e).__name__}")
    finally:
        try:
            page.set_viewport_size(before)
        except Exception:                 # noqa: BLE001
            pass
    return ngs


def selftest_dom() -> int:
    """★実ブラウザでの統合試験★（2026-08-04・Codex81回目の指摘5）

    手で組み立てた値ではなく、**本物のブラウザにHTMLを読ませて**
    抽出JSの結果を確かめる。tbodyの自動挿入・子の非表示・祖先の非表示。
    """
    import build_machine_pages as _bmp
    import build_new_article as _ba
    from playwright.sync_api import sync_playwright
    ok_all, ran = True, [0]

    def t(name, cond):
        nonlocal ok_all
        ran[0] += 1
        ok_all = ok_all and bool(cond)
        print(("✅" if cond else "❌") + " " + name)

    _IM = {"basis": "INDEPENDENT_MULTI"}     # ★本番の材料は必ず根拠を持つ★
    mat = {"adopted": {"model_code": {"value": "L1"},
                       "payout_range": {**_IM,
                                        "value": {"low": 97, "high": 110}},
                       "payout_rate": {**_IM,
                                       "value": {"1": "97%", "6": "110%"}}},
           "at_specs": {"adopted": [{**_IM, "mode": "MAIN_AT", "games": 30,
                                     "net": 2.8}]}}
    det = _ba.build_detail("zzz", "試験機", "2026-09", mat)
    inner = "".join(_bmp.render_section(x) for x in det["sections"])

    def page_of(body_extra="", wrap_style=""):
        return ("<html><head><meta charset='utf-8'></head><body>"
                f'<div id="articleSections"{wrap_style}>{inner}</div>'
                + body_extra + "</body></html>")

    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True)
        pg = b.new_page()
        try:
            pg.set_content(page_of())
            good = pg.evaluate(BOX_JS)
            t("★★本物のブラウザで、正しいページなら通る★★"
              "（表の tbody 自動挿入で誤検知しない・Codex81回目の指摘1）",
              judge_boxes(good, det) == [])
            t("　ブラウザは実際に tbody を足している（誤検知の元）",
              any("tbody" in (x.get("sig") or []) for x in good))

            # ★★木の比較（R15）を、実ブラウザで確かめる★★
            #   （2026-08-31・Codexの11回目。★対照実験をコードに残す★）
            _htmls = [_bmp.render_section(x) for x in det["sections"]]
            _exp = pg.evaluate(EXPECT_JS, _htmls)
            t("★★正しいページなら木も一致する★★（誤検知が無い）",
              judge_render(good, det, _exp) == [])
            _sw = pg.evaluate(EXPECT_JS, [
                h.replace('class="article-title"', 'class="別の名前"', 1)
                for h in _htmls])
            t("★★class の名前が違えば止める★★"
              "（直す前は「class があるか」しか見ていなかった）",
              any("class が違います" in x
                  for x in judge_render(good, det, _sw)))
            # ★文字の所属を動かす★＝タグの並びも連結した文字も変わらない
            #   ＝直す前の比べ方では**絶対に見つからない**（Codexの実例）
            _re2 = __import__("re")
            _fired = [0]

            def _merge(h):
                def rep(m):
                    _fired[0] += 1
                    return f"<th>{m.group(1)}{m.group(2)}</th><th></th>"
                return _re2.sub(r"<th>([^<]*)</th><th>([^<]*)</th>", rep, h, 1)

            _mg = pg.evaluate(EXPECT_JS, [_merge(h) for h in _htmls])
            t("★★文字がどの要素に属するかを見る★★"
              "（<th>A</th><th>B</th> と <th>AB</th><th></th> が同じ判定だった）",
              _fired[0] > 0
              and any("文字が違います" in x or "中身の数が違います" in x
                      for x in judge_render(good, det, _mg)))
            # ★★手書きの期待DOM★★（2026-08-31・Codexの12回目）
            #   ★R15は「実ページ と render_section が一致する」までしか
            #     言えない★＝両方が同じ誤りを持てば素通りする。
            #   ★これから移す形（ふつうの表）について、
            #     どちらでもない基準を1件、人が書いて置く★
            _tbl_sec = {"title": "基本スペック", "type": "table",
                        "tables": [{"headers": ["項目", "内容"],
                                    "rows": [["機種名", "試験機"],
                                             ["メーカー", "サミー"]]}]}
            _want_hand = {
                "tag": "div", "cls": "article-item",
                "at": {},
                "kids": [
                    {"tag": "h3", "cls": "article-title", "at": {},
                     "kids": ["基本スペック"]},
                    {"tag": "table", "cls": "data-table", "at": {}, "kids": [
                        {"tag": "tbody", "cls": None, "at": {}, "kids": [
                            {"tag": "tr", "cls": None, "at": {}, "kids": [
                                {"tag": "th", "cls": None, "at": {},
                                 "kids": ["項目"]},
                                {"tag": "th", "cls": None, "at": {},
                                 "kids": ["内容"]}]},
                            {"tag": "tr", "cls": None, "at": {}, "kids": [
                                {"tag": "td", "cls": None, "at": {},
                                 "kids": ["機種名"]},
                                {"tag": "td", "cls": None, "at": {},
                                 "kids": ["試験機"]}]},
                            {"tag": "tr", "cls": None, "at": {}, "kids": [
                                {"tag": "td", "cls": None, "at": {},
                                 "kids": ["メーカー"]},
                                {"tag": "td", "cls": None, "at": {},
                                 "kids": ["サミー"]}]}]}]}]}
            _got_hand = pg.evaluate(
                EXPECT_JS, [_bmp.render_section(_tbl_sec)])[0]
            _why = tree_problems("表", _got_hand, _want_hand)
            t("★★ふつうの表の形が、人が書いた基準と一致する★★"
              "（実ページと描き直しが同じ誤りを持っても、これは気づく）",
              _why == [])
            # ★★モード・ゾーンは「天井などの表」＋「見分け方の表」★★（2026-12-08・運営者が案Cを選択）
            #   ＝人が書いた基準を1件。①表ごとに「1列目＋最後の列」を先に全部
            #   ②真ん中の列がある表ごとに「1列目＋真ん中の列」（札＝真ん中の見出し）
            #   空のセルしか無い行はその表に出さない／同じ断り書きは1回だけ最後に
            import mode_grid as _mg_t
            _mz_sec = {"title": "モード・ゾーン", "type": "table",
                       "tables": [{"headers": ["モード", "見分け方", "期待"],
                                   "rows": [["通常A", "ロゴなし", ""],
                                            ["天国", "紫枠", "100G"]],
                                   "note": "確認できたものだけ"},
                                  {"headers": ["ゾーン", "見分け方"],
                                   "rows": [["1周期目", "AT後"]],
                                   "note": "確認できたものだけ"},
                                  # ★条件つきの表★（Codex review356 の2）＝最後の列が空の行は見分け方の表へ、
                                  #   説明が全部空の行は名前だけ天井などの表に残す／条件は見分け方の札にも付く
                                  {"label": "設定変更時",
                                   "headers": ["モード", "見分け方", "期待"],
                                   "rows": [["朝一A", "青", ""], ["朝一B", "", ""]]},
                                  # ★当たりやすいゲーム数の表（role=grid）★（2026-12-08）＝表の並びの最後に置いても、
                                  #   天井などの表のすぐ後に1つの表のまま出る／記号ごとの class／凡例は表の下（最後の断り書きには混ぜない）
                                  {"role": "grid", "label": "モードごとの当たりやすいゲーム数（AT・ボーナス終了後からのゲーム数・CZの当選）",
                                   "note": _mg_t.NOTE,
                                   "headers": ["G数", "通常A", "天国"],
                                   "rows": [["100G", "－", "天井"], ["101〜200G", "◎", "△"]]}]}

            def _p(cls, kids):
                return {"tag": "p", "cls": cls, "at": {}, "kids": kids}

            def _cells(tag, xs):
                return {"tag": "tr", "cls": None, "at": {}, "kids": [
                    {"tag": tag, "cls": None, "at": {}, "kids": [x] if x else []} for x in xs]}

            def _mzt(heads, rows):
                return {"tag": "table", "cls": "data-table mz-table", "at": {}, "kids": [
                    {"tag": "tbody", "cls": None, "at": {}, "kids": [
                        _cells("th", heads)] + [_cells("td", r) for r in rows]}]}
            _want_mz = {
                "tag": "div", "cls": "article-item", "at": {}, "kids": [
                    {"tag": "h3", "cls": "article-title", "at": {},
                     "kids": ["モード・ゾーン"]},
                    _mzt(["モード", "期待"], [["天国", "100G"]]),
                    _mzt(["ゾーン", "見分け方"], [["1周期目", "AT後"]]),
                    _p("settei-sub-label", ["設定変更時"]),
                    _mzt(["モード", "期待"], [["朝一B", ""]]),
                    _p("settei-sub-label", ["モードごとの当たりやすいゲーム数（AT・ボーナス終了後からのゲーム数・CZの当選）"]),
                    {"tag": "table", "cls": "data-table mx-table", "at": {}, "kids": [
                        {"tag": "tbody", "cls": None, "at": {}, "kids": [
                            _cells("th", ["G数", "通常A", "天国"]),
                            {"tag": "tr", "cls": None, "at": {}, "kids": [
                                {"tag": "td", "cls": None, "at": {}, "kids": ["100G"]},
                                {"tag": "td", "cls": "mx-none", "at": {}, "kids": ["－"]},
                                {"tag": "td", "cls": "mx-ceil", "at": {}, "kids": ["天井"]}]},
                            {"tag": "tr", "cls": None, "at": {}, "kids": [
                                {"tag": "td", "cls": None, "at": {}, "kids": ["101〜200G"]},
                                {"tag": "td", "cls": "mx-hi", "at": {}, "kids": ["◎"]},
                                {"tag": "td", "cls": "mx-lo", "at": {}, "kids": ["△"]}]}]}]},
                    _p("settei-note", [_mg_t.NOTE]),
                    _p("settei-sub-label", ["見分け方"]),
                    _mzt(["モード", "見分け方"], [["通常A", "ロゴなし"], ["天国", "紫枠"]]),
                    _p("settei-sub-label", ["設定変更時の見分け方"]),
                    _mzt(["モード", "見分け方"], [["朝一A", "青"]]),
                    _p("settei-note", ["確認できたものだけ"])]}
            _got_mz = pg.evaluate(
                EXPECT_JS, [_bmp.render_section(_mz_sec)])[0]
            t("★★モード・ゾーンの表の分け方が、人が書いた基準と一致する★★"
              "（空のセルしか無い行は出さない・同じ断り書きは1回だけ）",
              tree_problems("モード", _got_mz, _want_mz) == [])
            for _x in _why[:3]:
                print("    " + _x)
            t("　基準を1文字変えれば止める（この試験が効いている証拠）",
              tree_problems("表", _got_hand,
                            {**_want_hand, "cls": "別の名前"}) != [])

            # 子（本文）だけ隠す
            pg.set_content(page_of().replace('<p class="article-body">',
                                             '<p class="article-body" hidden>'))
            hid = pg.evaluate(BOX_JS)
            t("★★本文だけ隠したら止める★★（Codex81回目の指摘2）",
              any("中身がデータと違います" in x for x in judge_boxes(hid, det)))
            # 祖先を透明にする
            pg.set_content(page_of(wrap_style=' style="opacity:0"'))
            anc = pg.evaluate(BOX_JS)
            t("★★祖先を透明にしたら止める★★（箱だけ見ていると気づけない）",
              any("見えていません" in x for x in judge_boxes(anc, det)))
            # 祖先を切り抜く
            pg.set_content(page_of(wrap_style=' style="clip-path:inset(100%)"'))
            clp = pg.evaluate(BOX_JS)
            t("　祖先を clip-path で切り抜いても止める",
              any("見えていません" in x for x in judge_boxes(clp, det)))
            # ★子だけを透明にする★（2026-08-04・Codex82回目の指摘1）
            pg.set_content(page_of(body_extra=(
                "<style>#articleSections [data-section] > *"
                "{opacity:0}</style>")))
            ch1 = pg.evaluate(BOX_JS)
            t("★★子を opacity:0 で消したら止める★★（innerTextでは残っていた）",
              any("中身がデータと違います" in x for x in judge_boxes(ch1, det)))
            pg.set_content(page_of(body_extra=(
                "<style>#articleSections [data-section] > *"
                "{clip-path:inset(100%)}</style>")))
            ch2 = pg.evaluate(BOX_JS)
            t("★★子を clip-path で切り抜いても止める★★",
              any("中身がデータと違います" in x for x in judge_boxes(ch2, det)))
            # ★何も切り取らない clip-path で誤検知しない★（Codex82回目・厚み）
            pg.set_content(page_of(wrap_style=' style="clip-path:inset(0)"'))
            ok2 = pg.evaluate(BOX_JS)
            t("　clip-path:inset(0)（何も隠さない指定）では止めない",
              judge_boxes(ok2, det) == [])
            # ★骨組みだけの記事データは止める★（Codex82回目の指摘2）
            import build_new_article as _ba2
            skel = {"slug": "zzz",
                    "sections": [{"title": x, "body": []}
                                 for x in _ba2.SECTION_ORDER]
                    + [{"title": _ba2.RUMOR_SECTION["title"], "body": []}]}
            pg.set_content(page_of())
            t("★★タイトルだけ残して本文が空の記事データは止める★★",
              any("中身がありません" in x for x in
                  judge_boxes(pg.evaluate(BOX_JS), skel)))
        finally:
            b.close()
    print(f"{ran[0]}/{ran[0]} 合格" if ok_all else "不合格あり")
    return 0 if ok_all else 1


def selftest() -> int:
    """★R13の判定を、ブラウザ無しで確かめる★（2026-08-04・Codex80回目の指摘5）

    ブラウザから取る値（boxes）を手で組み立てて、判定関数だけを試す。
    """
    import build_machine_pages as _bmp
    import build_new_article as _ba
    ok_all, ran = True, [0]

    def t(name, cond):
        nonlocal ok_all
        ran[0] += 1
        ok_all = ok_all and bool(cond)
        print(("✅" if cond else "❌") + " " + name)

    _IM = {"basis": "INDEPENDENT_MULTI"}     # ★本番の材料は必ず根拠を持つ★
    mat = {"adopted": {"model_code": {"value": "L1"},
                       "payout_range": {**_IM,
                                        "value": {"low": 97, "high": 110}},
                       "payout_rate": {**_IM,
                                       "value": {"1": "97%", "6": "110%"}}},
           "at_specs": {"adopted": [{**_IM, "mode": "MAIN_AT", "games": 30,
                                     "net": 2.8}]}}
    det = _ba.build_detail("zzz", "試験機", "2026-09", mat)

    def box_of(sec):
        rendered = _bmp.render_section(sec)
        return {"title": sec["title"],
                "pending": (sec["title"]
                            if _ba.is_pending_body(sec.get("body")) else None),
                "tag": "div", "has_cls": True, "shown": True,
                "heading": sec["title"], "sig": _sig_of(rendered),
                "text": "".join(_hc.visible_text(
                    "<body>" + rendered + "</body>").split())}
    good = [box_of(x) for x in det["sections"]]
    t("★正しい最終DOMなら通る★", judge_boxes(good, det) == [])
    t("★★箱が1つも無ければ止める★★"
      "（JSが作らない不具合が素通りしていた・Codex80回目の指摘1）",
      any("箱がデータと違います" in x for x in judge_boxes([], det)))
    t("　順番が違えば止める",
      any("箱がデータと違います" in x for x in
          judge_boxes(list(reversed(good)), det)))
    t("★★opacity等で見えなくしていたら止める★★",
      any("見えていません" in x for x in
          judge_boxes([{**good[0], "shown": False}] + good[1:], det)))
    t("★★クラスが article-item-broken のような別物なら止める★★"
      "（部分一致で通っていた・Codex80回目の指摘4）",
      any("箱の作りが違います" in x for x in
          judge_boxes([{**good[0], "has_cls": False}] + good[1:], det)))
    t("　見出しが直下の h3.article-title でなければ止める",
      any("見出しが違います" in x for x in
          judge_boxes([{**good[0], "heading": None}] + good[1:], det)))
    t("★★表を段落に潰したら止める★★（作りの並びで見る・指摘2）",
      any("表や段落が壊れています" in x for x in judge_boxes(
          [{**b, "sig": [x.replace("table", "p").replace("tr", "p")
                         .replace("th", "p").replace("td", "p")
                         for x in b["sig"]]} if b["title"] == "設定示唆まとめ"
           else b for b in good], det)))
    t("★★本文を消したら止める★★",
      any("中身がデータと違います" in x for x in judge_boxes(
          [{**b, "text": b["title"]} if b["title"] == "ゲーム性" else b
           for b in good], det)))
    t("　未確認の箱の目印が無ければ止める",
      any("目印がありません" in x for x in judge_boxes(
          [{**b, "pending": None} if b["pending"] else b for b in good], det)))
    # ---- R14: 目次表（2026-08-31・台帳#523）
    #   ★材料は手で組み立てる★（本番のデータに貼り付けない・罠㉙）
    #   ★旧形式の材料はチェッカーと狙い目の文を持つ★（2026-12-25＝無い機種は箱ごと出さない決まりにした）
    _legacy = {"slug": "zzz_legacy", "name": "試験機", "strategy": "通常500G〜",
               "checker": {"normal": {"good": 500}}}
    _dec14 = _pd.decide_from_claims([], "normal")
    _auto = {"slug": "zzz_auto", "name": "試験機2",
             # ★版は判定書が名乗るものに合わせる★（食い違いは別の検査の担当）
             "publication_policy": _dec14["schema_version"],
             "page_decision": _dec14}
    _prev = {"slug": "zzz_prev", "name": "試験機3", "status": "preview"}
    _det14 = {"sections": [{"title": "天井・恩恵", "body": ["x"]},
                           {"title": "基本スペック", "body": ["x"]}]}
    _want_legacy = expected_toc(_legacy, _det14, {})
    t("★旧形式は道具も節も並ぶ★",
      _want_legacy == ["狙い目チェッカー", "狙い目早見表", "基本情報",
                       "天井・恩恵", "基本スペック", "ポチポチくん"])
    t("★ポチポチくんが使えない機種は出さない★",
      "ポチポチくん" not in expected_toc(_legacy, _det14,
                                        {"zzz_legacy": "設定差なし"}))
    t("★★新台経路は道具を1つも出さない★★"
      "（ひな型がチェッカー・早見表を隠し、ポチポチくんも使えないため）",
      expected_toc(_auto, _det14, {})
      == ["基本情報", "天井・恩恵", "基本スペック"])
    # ★★指紋がそろった新台はチェッカーと早見表が出る（ポチポチくんは出ない）★★（2026-10-04）
    import target_projection as _tpx
    _ck_line = {"unit": "G", "modes": [{"key": "normal", "label": "通常"}],
                "normal": {"ceiling": 900, "caution": 300, "good": 400, "excellent": 600}}
    _auto_l = {**_auto, "checker": _ck_line}
    _f = _tpx.detail_fields(_auto_l)
    _det_s = {**_det14, "summaryBoxes": _f["summaryBoxes"], "targetProjection": _f["projection"],
              "sections": [{"title": _tpx.SECTION_TITLE, "body": _f["body"]}] + _det14["sections"]}
    _auto_s = {**_auto_l, "targetProjection": _f["projection"]}
    t("★★指紋がそろった新台は、目次にチェッカーと早見表が並ぶ（ポチポチくんは出ない）★★",
      expected_toc(_auto_s, _det_s, {})[:3] == ["狙い目チェッカー", "狙い目早見表", "基本情報"]
      and "ポチポチくん" not in expected_toc(_auto_s, _det_s, {}))
    t("★★線はあっても指紋が無い（線を書いた直後）新台は出さない★★",
      expected_toc(_auto_l, _det_s, {})[0] == "基本情報")
    t("　preview も同じ（道具が隠れている）",
      expected_toc(_prev, _det14, {})
      == ["基本情報", "天井・恩恵", "基本スペック"])
    t("★★判定書が壊れていたら黙って旧形式にせず止める★★",
      _raises(lambda: expected_toc(
          {**_auto, "page_decision": {"schema_version": "こわれ"}},
          _det14, {})))

    # ---- R17: 新台の期待値早見表（2026-10-04）
    _ok_v = {"mode": "normal", "heads": ["打ち出しG数", "天井まで", "直行なら投入"], "judged": 0, "notes": ""}
    t("★★新台ページの期待値早見表に『当サイト判定』『狙い目比』が出ていたら止める★★"
      "（記事は狙い目未確認のまま、2AIの線で判定が出て食い違っていた）",
      len(judge_auto_ev(True, [{**_ok_v, "heads": _ok_v["heads"] + ["当サイト判定"]}])) == 1
      and len(judge_auto_ev(True, [{**_ok_v, "heads": ["打ち出しG数", "狙い目比"]}])) == 1)
    t("★★帯の表（見出し『判定』・判定の印の付いた行）でも止める★★（代役の指摘・天井が無い欄）",
      len(judge_auto_ev(True, [{"mode": "reset", "heads": ["G数帯", "判定"], "judged": 3, "notes": ""}])) == 1
      and len(judge_auto_ev(True, [{**_ok_v, "judged": 2}])) == 1)
    t("★★2番目以降のモードだけに判定が出ても止める★★",
      len(judge_auto_ev(True, [_ok_v, {"mode": "reset", "heads": ["G数帯", "判定"], "judged": 1, "notes": ""}])) == 1)
    t("　『狙い目比』の注記だけが残っても止める",
      len(judge_auto_ev(True, [{**_ok_v, "notes": "「狙い目比」は、当サイトの狙い目ラインを±0円…"}])) == 1)
    t("　天井までと投入額だけなら通る／既存機種は対象外",
      judge_auto_ev(True, [_ok_v]) == []
      and judge_auto_ev(False, [{"mode": "x", "heads": ["判定"], "judged": 5, "notes": "狙い目比"}]) == [])

    def _toc_of(labels, shown=True, exists=True, target_shown=True,
                doc="https://x/machines/zzz/"):
        return {"block_shown": shown, "here": "https://x/machines/zzz/",
                "items": [{"label": x, "id": "i%d" % i, "doc": doc,
                           "exists": exists, "shown": target_shown}
                          for i, x in enumerate(labels)]}
    t("★期待どおりなら通る★", judge_toc(_toc_of(_want_legacy),
                                        _want_legacy) == [])
    t("★★節が1つ落ちたら止める★★（目次と本文が同じように壊れても気づく）",
      any("目次の中身が違います" in x for x in
          judge_toc(_toc_of([x for x in _want_legacy if x != "基本スペック"]),
                    _want_legacy)))
    t("★★新台なのにチェッカーが目次に出ていたら止める★★",
      any("目次の中身が違います" in x for x in
          judge_toc(_toc_of(["狙い目チェッカー"] + _want_legacy),
                    _want_legacy)))
    t("★★押すと別のページへ行くなら止める★★"
      "（<base href=\"/\"> があると `#id` だけのリンクはトップへ飛ぶ）",
      any("別のページへ行きます" in x for x in
          judge_toc(_toc_of(_want_legacy, doc="https://x/"), _want_legacy)))

    # ---- R16: 交換率を切り替えたあとの狙い目（2026-09-11・Codexの指摘）----
    #   ★ここが無いと、画面が古い予備生成器へ落ちても誰も気づかない★
    #   （実際に control 実験で再現＝画面『通常720G〜…』／作った文『』）
    def _jr(shown, want, ceil_before=None, ceils=None,
            roles=None, labels=None, rlab=None):
        ks = list(want) or list(shown)
        return judge_rates(
            shown, want, ceil_before if ceil_before is not None else [],
            ceils if ceils is not None else {k: [] for k in ks},
            roles if roles is not None else {k: 1 for k in ks},
            labels if labels is not None else {k: "5.6枚狙い目" for k in ks},
            rlab if rlab is not None else {k: "5.6枚" for k in ks})

    t("★交換率ごとに一致していれば通る★",
      _jr({"eq56": "通常570G〜", "rate45": "通常720G〜"},
          {"eq56": "通常570G〜", "rate45": "通常720G〜"},
          labels={"eq56": "5.6枚狙い目", "rate45": "7.0枚狙い目"},
          rlab={"eq56": "5.6枚", "rate45": "7.0枚"}) == [])
    t("★★画面が作った文と違えば止める★★"
      "／★止めないと、画面側だけ古い作り方へ落ちても緑になる★",
      any("作った文と違います" in x for x in
          _jr({"eq56": "通常999G〜"}, {"eq56": "通常570G〜"})))
    t("★★作った文が空のときに、画面へ何か出ていたら止める★★"
      "／★これが「鍵が無い」と「中身が空」を取り違えた時の姿★",
      any("作った文と違います" in x for x in
          _jr({"rate45": "通常720G〜"}, {"rate45": ""},
              labels={"rate45": "7.0枚狙い目"}, rlab={"rate45": "7.0枚"})))
    t("　作った文が空で、画面も空なら通る",
      _jr({"rate45": ""}, {"rate45": ""},
          labels={"rate45": "7.0枚狙い目"}, rlab={"rate45": "7.0枚"}) == [])
    t("★交換率のボタンが無ければ止める★",
      any("ボタンがありません" in x for x in _jr({}, {"eq56": "通常570G〜"})))
    t("★狙い目の箱が出ていなければ止める★",
      any("出ていません" in x for x in
          _jr({"eq56": None}, {"eq56": "通常570G〜"})))
    # ★★ここから review108 の指摘★★
    t("★★作った文が無いことを「通す理由」にしない★★"
      "／★交換率を持つ機種はもう移行済みなので、作れていない＝止める★",
      any("作られていません" in x for x in
          _jr({"eq56": "なんでも"}, {"eq56": None})))
    t("★★途中の交換率で天井が壊れたら止める★★"
      "／★前後だけ見ると、最後に戻れば気づかない★",
      any("天井の箱が変わります" in x for x in
          _jr({"eq56": "通常570G〜"}, {"eq56": "通常570G〜"},
              ceil_before=["リセット天井=600pt"],
              ceils={"eq56": ["リセット狙い=150G"]})))
    t("★★狙い目の箱の印がちょうど1つでなければ止める★★"
      "／★値だけ見ていると、手書きの箱を先頭に置かれて本物の壊れを見逃す★",
      any("印が 2 個です" in x for x in
          _jr({"eq56": "通常570G〜"}, {"eq56": "通常570G〜"},
              roles={"eq56": 2})))
    t("★★見出しが交換率に追いついていなければ止める★★",
      any("見出しが追いついていません" in x for x in
          _jr({"eq56": "通常570G〜"}, {"eq56": "通常570G〜"},
              labels={"eq56": "等価狙い目"})))
    t("　印が0個のときも止める（印を出していない＝所有権が分からない）",
      any("印が 0 個です" in x for x in
          _jr({"eq56": "通常570G〜"}, {"eq56": "通常570G〜"},
              roles={"eq56": 0})))
    # ★★観測が欠けていることを「通す理由」にしない★★（Codexの指摘1）
    #   ★採取する行を1つ外すと、その検査ごと消えていた（罠③のR16版）★
    t("★★印を数えていなければ止める★★"
      "／★採取を外しただけで印の検査が消えるのが、直す前の姿★",
      any("印を数えていません" in x for x in
          judge_rates({"eq56": "x"}, {"eq56": "x"}, [], {"eq56": []},
                      {}, {"eq56": "5.6枚狙い目"}, {"eq56": "5.6枚"})))
    t("★★見出しを読んでいなければ止める★★",
      any("見出しを読んでいません" in x for x in
          judge_rates({"eq56": "x"}, {"eq56": "x"}, [], {"eq56": []},
                      {"eq56": 1}, {}, {"eq56": "5.6枚"})))
    t("★★天井を読んでいなければ止める★★",
      any("天井の箱を読んでいません" in x for x in
          judge_rates({"eq56": "x"}, {"eq56": "x"}, [], {},
                      {"eq56": 1}, {"eq56": "5.6枚狙い目"}, {"eq56": "5.6枚"})))
    t("★★採取して渡す配線が残っている★★"
      "／★採取を1行外すだけで、その検査ごと消える（罠③）★",
      r16_wiring_problems() == [])
    t("　（対照）採取を1行外したら言う",
      any("印を採取していません" in x for x in
          r16_wiring_problems("（採取の行が無い写し）")))
    t("★★見出しは完全一致で見る★★"
      "／★部分一致だと、別の見出しでも通る★",
      any("見出しが追いついていません" in x for x in
          judge_rates({"eq56": "x"}, {"eq56": "x"}, [], {"eq56": []},
                      {"eq56": 1}, {"eq56": "5.6枚狙い目（暫定）"},
                      {"eq56": "5.6枚"})))
    t("★★飛び先が無ければ止める★★",
      any("飛び先がありません" in x for x in
          judge_toc(_toc_of(_want_legacy, exists=False), _want_legacy)))
    t("★★飛び先が見えていなければ止める★★",
      any("飛び先が読者に見えていません" in x for x in
          judge_toc(_toc_of(_want_legacy, target_shown=False), _want_legacy)))
    t("★★目次そのものが見えていなければ止める★★（opacity:0 等）",
      any("見えていません" in x for x in
          judge_toc(_toc_of(_want_legacy, shown=False), _want_legacy)))
    t("　並ぶものが1つなら目次を出さないのが正しい",
      judge_toc({"block_shown": False, "items": []}, ["基本情報"]) == [])
    t("　並ぶものが1つなのに目次が出ていたら止める",
      any("なのに目次が出ています" in x for x in
          judge_toc({"block_shown": True, "items": []}, ["基本情報"])))

    t("　中身がある箱に未確認の目印が付いていたら止める",
      any("未確認の目印が付いています" in x for x in judge_boxes(
          [{**b, "pending": b["title"]} if not b["pending"] else b
           for b in good], det)))
    t("★★新台なのに記事データが空なら不合格★★"
      "（対象外にしていた＝fail-open・Codex81回目の指摘3）",
      any("契約と違います" in x for x in
          judge_boxes([], {"slug": "zzz", "sections": []})))
    t("★★タイトルだけで本文が空の骨組みも不合格★★（Codex82回目の指摘2）",
      any("中身がありません" in x for x in judge_boxes([], {
          "slug": "zzz",
          "sections": [{"title": x, "body": []}
                       for x in _ba.SECTION_ORDER]
          + [{"title": _ba.RUMOR_SECTION["title"], "body": []}]})))
    t("★★記事データを読めない（None）場合も不合格★★",
      any("読めません" in x for x in judge_boxes([], None)))
    # ★★木で比べる★★（2026-08-31・Codexの11回目）
    #   ★どれも「タグの並び＋連結した文字」では見つからない★
    def _n(tag, cls=None, at=None, kids=None):
        return {"tag": tag, "cls": cls, "at": at or {}, "kids": kids or []}

    _tr_ok = _n("tr", kids=[_n("th", kids=["A"]), _n("td", kids=["B"])])
    t("　同じ木なら何も言わない", tree_problems("x", _tr_ok, _tr_ok) == [])
    _tr_ng = _n("tr", kids=[_n("th", kids=["AB"]), _n("td", kids=[])])
    t("★★文字がどの要素に属するかを見る★★"
      "（<th>A</th><td>B</td> と <th>AB</th><td></td> が同じ判定だった）",
      tree_problems("x", _tr_ng, _tr_ok) != [])
    t("★★空白の有無を見る★★（「設定 1」と「設定1」が同じ判定だった）",
      tree_problems("x", _n("td", kids=["設定 1"]),
                    _n("td", kids=["設定1"])) != [])
    t("★★class の名前を見る★★（あるかどうかだけを見ていた）",
      tree_problems("x", _n("table", cls="settei-table"),
                    _n("table", cls="data-table")) != [])
    t("★★リンク先を見る★★",
      tree_problems("x", _n("a", at={"href": "https://a/"}, kids=["公式"]),
                    _n("a", at={"href": "https://b/"}, kids=["公式"])) != [])
    t("　列の結合（colspan）を見る",
      tree_problems("x", _n("td", at={"colspan": "2"}),
                    _n("td")) != [])
    t("　タグが違えば言う",
      tree_problems("x", _n("p", kids=["a"]), _n("div", kids=["a"])) != [])
    t("　中身の数が違えば言う",
      tree_problems("x", _n("tr", kids=[_n("td")]),
                    _n("tr", kids=[_n("td"), _n("td")])) != [])
    t("　木が作れなかったら言う（期待のHTMLが1つの箱にならない）",
      tree_problems("x", None, _tr_ok) != []
      and tree_problems("x", _tr_ok, None) != [])
    # ★★木の比較が judge_render に繋がっているか★★（罠⑤＝配線漏れ）
    _det_tree = {"sections": [{"title": "基本スペック",
                               "body": ["天井は1200Gです"]}]}
    _rend = _bmp_for_test().render_section(_det_tree["sections"][0])
    _box_tree = {"title": "基本スペック", "pending": None, "tag": "div",
                 "has_cls": True, "shown": True, "heading": "基本スペック",
                 "sig": _sig_of(_rend),
                 "text": "".join(_hc.visible_text(
                     "<body>" + _rend + "</body>").split()),
                 "tree": _n("div", cls="article-item")}
    t("★★木が違えば judge_render が言う★★（配線漏れなら黙る）",
      any("class が違います" in x or "中身の数が違います" in x
          for x in judge_render([_box_tree], _det_tree,
                                [_n("div", cls="別の名前")])))
    t("　期待の木を渡さなければ、木の比較はしない（従来どおり）",
      judge_render([_box_tree], _det_tree) == [])

    t("　ブラウザが足す tbody は作りの違いに数えない",
      judge_boxes([{**b, "sig": (b["sig"][:1] + ["tbody"] + b["sig"][1:])}
                   for b in good], det) == [])
    # ★★R18：スマホの幅で横にはみ出していないか★★（2026-11-25・運営者）
    t("★★R18：ページの横幅が画面より広ければ NG（東京喰種の 470px／390px）★★",
      judge_phone_width(390, {"W": 390, "sw": 470, "bad": ["TABLE.data-table「項目 設定1」"]}) != [])
    t("　画面の幅に収まっていれば OK（欄の中だけで横に送れる表は数えない）",
      judge_phone_width(390, {"W": 390, "sw": 390, "bad": ["TABLE.data-table「項目」"]}) == [])
    t("　測れなければ OK にしない", judge_phone_width(360, None) != [] and judge_phone_width(360, {"W": 360}) != [])
    t("　R18 は検査の本体から必ず呼ばれる（呼び忘れると誰も見ない）",
      "ngs += check_phone_width(page)" in __import__("inspect").getsource(_check_page))
    # ★★R19：狙い目チェッカーの判定の文が壊れていないか★★（2026-12-25・総点検で見つけた「目安はundefinedG〜」）
    _r19 = lambda text, note="": {"visible": True, "texts": [{"mode": "normal", "value": 300, "text": text, "note": note}]}
    t("★★R19：判定の文に undefined が出ていれば NG（昔の機種5台で実際に出ていた文）★★",
      judge_checker_texts(_r19("× 目安に達していません（目安はundefinedG〜）")) != [])
    t("　NaN・[object Object]・null も NG／注記に出ていても NG",
      judge_checker_texts(_r19("× 目安に達していません（目安はNaNG〜）")) != []
      and judge_checker_texts(_r19("[object Object]")) != []
      and judge_checker_texts(_r19("◯ 当サイトの目安に到達しています", "null")) != [])
    t("★★日本語にはさまれた null・単位の前の null も NG（「目安はnullG〜」の形）★★",
      judge_checker_texts(_r19("× 目安に達していません（目安はnullG〜）")) != []
      and judge_checker_texts(_r19("△ 目安の手前です（目安はundefinedまいる〜）")) != [])
    t("　数値を入れる前に判定の文を空にする（判定が落ちた欄で、前の欄の文を読んで合格にしない）",
      "if (rt) rt.textContent = '';" in CHECKER_TEXTS_JS)
    t("　ふつうの判定の文は OK（数値の入った文・未確認の案内）",
      judge_checker_texts(_r19("× 目安に達していません（目安は600G〜）", "AT間999G+αでAT当選。")) == []
      and judge_checker_texts(_r19("この欄の目安は当サイトでは未確認です")) == [])
    t("　入力欄が見えていない機種（箱ごと隠した・設定狙い専用）は見ない",
      judge_checker_texts({"visible": False, "texts": []}) == [])
    t("　入力欄が見えているのに文が読めなければ OK にしない（空・読み取りなし・壊れた形）",
      judge_checker_texts({"visible": True, "texts": []}) != []
      and judge_checker_texts(_r19("")) != [] and judge_checker_texts(None) != [])
    t("　R19 は検査の本体から必ず呼ばれる",
      "judge_checker_texts(page.evaluate(CHECKER_TEXTS_JS))" in __import__("inspect").getsource(_check_page))
    # ★★描画が終わった印を待つ★★（2026-12-25・0.5秒の決め打ちで見せかけの赤が3日続いた）
    class _PageDone:
        def wait_for_function(self, _js, timeout=0):
            return True
    class _PageNever:
        def wait_for_function(self, _js, timeout=0):
            raise TimeoutError("timeout")
    t("★★描画が終わった印が出れば True・出なければ False（黙って通さない）★★",
      wait_rendered(_PageDone()) is True and wait_rendered(_PageNever()) is False)
    _src1 = __import__("inspect").getsource(_check_page)
    t("　検査の本体は印を待ち、出なければ R0 の赤にする",
      "rendered = wait_rendered(page)" in _src1 and "if not rendered:" in _src1 and "R0: " in _src1)
    # ★文字が在るかではなく、本物の check_one を動かして確かめる★（罠⑥・2026-12-26）
    class _PageStuck(_PageNever):
        def on(self, *_a, **_k):
            pass
        def remove_listener(self, *_a, **_k):
            pass
        def goto(self, *_a, **_k):
            pass
        def __getattr__(self, name):          # 印が出ていないのに先の検査へ進んだら、ここで分かる
            raise RuntimeError(f"描画の途中のページを読みに行きました: {name}")
    try:
        _stuck = check_one(_PageStuck(), {"slug": "zzz_x", "name": "x"})
    except Exception as _e:                   # noqa: BLE001
        _stuck = [f"例外: {_e}"]
    t("★★印が出なければ、ほかの検査へ進まずに R0 だけを返す（描画の途中の姿を読んだ赤を並べない）★★",
      len(_stuck) == 1 and _stuck[0].startswith("R0: "))
    # ★★R7：途中で止まったプログラムの例外★★（2026-12-26）
    class _PageThrow(_PageStuck):
        fire = ()
        def __init__(self):
            self.h = {}
        def on(self, name, fn):
            self.h[name] = fn
        def remove_listener(self, name, fn):
            if self.h.get(name) is fn:
                del self.h[name]
        def goto(self, *_a, **_k):
            for name, ev in self.fire:
                if name in self.h:
                    self.h[name](ev)

    class _Msg:
        def __init__(self, type_, text):
            self.type, self.text = type_, text

    class _Exc(Exception):
        stack = ""

    def _run7(*fire):
        p7 = _PageThrow()
        p7.fire = fire
        return check_one(p7, {"slug": "zzz_x", "name": "x"}), p7.h

    _tag = _Exc("x is not a function")
    _tag.stack = "at https://www.googletagmanager.com/gtag/js"
    _r7, _left = _run7(("pageerror", _Exc("a is undefined")))
    t("★★捕まえられていない例外を見落とさない（描画が止まったときも、R0 と一緒に原因を言う）★★",
      [x[:3] for x in _r7] == ["R0:", "R7:"] and "a is undefined" in _r7[1])
    t("　聞き手は1機種ごとに外す（次の機種のエラーと混ざらない）", _left == {})
    t("　console.error も今までどおり知らせる・ふつうの表示は知らせない",
      len(_run7(("console", _Msg("error", "boom")))[0]) == 2
      and len(_run7(("console", _Msg("log", "boom")))[0]) == 1)
    t("　よそのプログラム（計測・広告）の例外は知らせない", len(_run7(("pageerror", _tag))[0]) == 1)
    t("　同じ文は1回・最大3件",
      judge_page_errors(["a", "a", "b", "c", "d"]) == ["R7: a", "R7: b", "R7: c"]
      and judge_page_errors([]) == [])
    # ★★目次の期待値：出ない箱を目次に並べない★★（2026-12-25）
    _m_none = {"slug": "zzz_x", "name": "x"}
    _m_ck = {"slug": "zzz_x", "name": "x", "strategy": "通常500G〜", "checker": {"normal": {"good": 500}}}
    t("★★チェッカーのデータが無い機種は「狙い目チェッカー」が目次に出ない・箱も狙い目の文も無ければ「狙い目早見表」も出ない★★",
      expected_toc(_m_none, {"sections": []}, {})[:1] == ["基本情報"])
    t("　チェッカーのデータと狙い目の文がある機種は、今までどおり両方出る",
      expected_toc(_m_ck, {"sections": []}, {})[:3] == ["狙い目チェッカー", "狙い目早見表", "基本情報"])
    import build_machine_pages as _bmp19
    t("★★要約の箱が無い機種は、狙い目の文を「狙い目」の箱として出す（「天井」の見出しで出さない・「ヤメ時 -」を並べない）★★",
      _bmp19.summary_boxes_of({"strategy": "通常500G〜"}, {})
      == [{"label": "狙い目", "role": "target", "value": "通常500G〜"}])
    t("　要約の箱があればそれを出す／箱も狙い目の文も無ければ空（早見表の枠ごと隠す）",
      _bmp19.summary_boxes_of({"strategy": "通常500G〜"}, {"summaryBoxes": [{"label": "天井", "value": "999G"}]})
      == [{"label": "天井", "value": "999G"}]
      and _bmp19.summary_boxes_of({}, {}) == [] and _bmp19.summary_boxes_of({"strategy": ""}, {"summaryBoxes": []}) == [])
    t("　チェッカーの箱を出すのは、機種行に checker がある機種だけ（無い・空・形が違うものは出さない）",
      _bmp19.has_checker_data({"checker": {"normal": {"good": 500}}}) is True
      and _bmp19.has_checker_data({}) is False and _bmp19.has_checker_data({"checker": {}}) is False
      and _bmp19.has_checker_data({"checker": None}) is False)
    t("　要約の箱があれば、狙い目の文が無くても「狙い目早見表」は出る",
      "狙い目早見表" in expected_toc(_m_none, {"sections": [], "summaryBoxes": [{"label": "天井", "value": "999G"}]}, {}))
    print(f"{ran[0]}/{ran[0]} 合格" if ok_all else "不合格あり")
    return 0 if ok_all else 1


def main():
    global SITE_URL
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true",
                        help="R13の判定をブラウザ無しで試す")
    parser.add_argument("--selftest-dom", action="store_true",
                        help="R13の抽出を実ブラウザで試す")
    parser.add_argument("--slug", help="特定の1機種だけチェック")
    parser.add_argument("--limit", type=int, help="先頭N機種だけチェック")
    parser.add_argument("--json", action="store_true", help="JSON形式で結果を出力")
    parser.add_argument("--base-url", help="検査対象のベースURL（省略時は本番。ローカル検査は http://localhost:8000 等）")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    if args.selftest_dom:
        return selftest_dom()

    if args.base_url:
        SITE_URL = args.base_url.rstrip("/")

    machines = load_machines()
    if args.slug:
        machines = [m for m in machines if m["slug"] == args.slug]
        if not machines:
            print(f"slug '{args.slug}' が machines.json に見つかりません")
            sys.exit(2)
    elif args.limit:
        machines = machines[: args.limit]

    from playwright.sync_api import sync_playwright

    all_results: dict[str, list[str]] = {}
    total_ng = 0
    started = time.time()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()

        for i, m in enumerate(machines, 1):
            slug = m["slug"]
            t0 = time.time()
            try:
                ngs = check_one(page, m)
            except Exception as e:
                ngs = [f"[例外] {e}"]
            elapsed = time.time() - t0
            all_results[slug] = ngs
            total_ng += len(ngs)
            mark = "✅" if not ngs else "❌"
            if not args.json:
                print(f"[{i:3}/{len(machines):3}] {mark} {slug} ({elapsed:.1f}s)" + (f"  NG:{len(ngs)}件" if ngs else ""))
                for ng in ngs:
                    print(f"     - {ng}")

        browser.close()

    elapsed_total = time.time() - started

    if args.json:
        print(json.dumps(all_results, ensure_ascii=False, indent=2))
    else:
        print(f"\n=== レンダリング監査完了 ({elapsed_total:.1f}秒・{len(machines)}機種・NG合計 {total_ng}件) ===")

    sys.exit(0 if total_ng == 0 else 1)


if __name__ == "__main__":
    raise SystemExit(main() or 0)
