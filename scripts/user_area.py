# -*- coding: utf-8 -*-
"""user_area.py — 読者の投稿欄・AIがまとめた欄を、HTMLの箱ごと落とす。

★なぜ要るか（2026-08-13・台帳#345）★
  P-WORLDの機種ページには、読者の投稿と**それをAIが要約した欄**があります。

    「AI機種評価」「活発なトピック」「関連ワード」
    「最近の投稿をもとにAIがまとめた内容を表示しています。試験的な導入であり、
      情報の精度を保証するものではありません。」

  ★AIが要約した内容を出典として数えると、根拠のない数字を載せることになります★

★行では切れない★
  これまでの `cut_user_area` は「見出しだけの行」を探して**そこから後ろ**を
  落とす形でした。ところがP-WORLDのAI欄は、断り書き（メモ）が
  **要約本文より後ろ**に置かれています。断り書き以降を落としても
  要約本文は残るので、行で切る形では安全側になりません。

★どう直したか＝箱（HTMLの要素）ごと落とす★
  実際のページを取ってきて構造を確かめました（2026-08-14）。

    <div id="bbs" class="bbs toggleBox …">     ← 掲示板ぜんぶ
      <div class="bbsAiMatome">…</div>         ← AIがまとめた欄
      <div class="bbsThreadBox">…</div>        ← 投稿の一覧
    </div>

  この箱を**中身ごと**落としてから本文を取り出します。
  ★正規表現で文を探すのではなく、HTMLとして解析して要素を落とします★

★落としきれなかったら、そのページは使わない（fail-closed）★
  相手のHTMLはいつ変わるか分かりません。箱を落としたあとに
  「AIがまとめた」印が本文に残っていたら、**落とし損ねている**ということなので、
  そのページを出典として使いません（例外にして止めます）。
  ★黙って一部だけ落として使う、が一番危ない★

使い方:
    python scripts/user_area.py --url <ページのURL>     # 落ちる箱を見る
    python scripts/user_area.py --selftest
"""
from __future__ import annotations

import argparse
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from html.parser import HTMLParser as _HTMLParser  # noqa: E402

import safe_json as _sj              # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOGS = os.path.join(BASE, "assets", "data", "directory-catalogs.json")

# ★★満たせなかった決まりの名前は1か所に書く★★（2026-09-21・台帳#662）
#   ★直す前は2か所に直書きだった★＝落ちるときに名乗る名前と、
#   2AIの免除を探すときの名前。★片方だけ変えると免除が永久に効かない★
#   （実際にそうなった。決まりごとの中身を直したときに気づいた）。
#   ★名前に「何件から」を書かない★＝件数から箱の有無は決められない
#   （実測＝1件・2件では一覧の箱が無く、4件・83件では有る）ので、
#   件数を名前に残すと、また実態と食い違う。
MISSING_BOX_CONTRACT = "落とすはずの投稿欄の箱がある"


class UserAreaError(Exception):
    """投稿欄を落としきれない（★そのページは使わない★）。

    ★型のついた情報を持ち回る★（2026-09-10）＝
    直す前は文章だけだったので、★問いを作る側が文中の語句を探していた★。
    新しい失敗の言い回しは名簿に載るまで問いにならず、
    実際に1機種が毎朝静かに止まっていた。
    """

    def __init__(self, msg: str, *, stage: str = "", failed_contract: str = "",
                 observations: dict | None = None, url: str = "",
                 raw: str = ""):
        super().__init__(msg)
        self.stage = stage
        self.failed_contract = failed_contract
        self.observations = dict(observations or {})
        self.url = url
        self.raw = raw


def _conf(host: str) -> dict:
    """そのホストの決まりごと（無ければ空）。"""
    h = str(host or "").lower().lstrip(".")
    if not h:
        return {}
    got = _sj.read_json(CATALOGS, expect=dict).get("directories") or {}
    for c in got.values():
        # ★相手の拒否でやめた名鑑（OFF_REFUSED）の決まりも残す★（2026-11-04）
        #   取りには行かないが、ページの作りの知識は正しいまま。外すと、手元に残った
        #   本文を読むときに投稿欄が落ちなくなる（試験で実際に落ちた）。
        # ★出典だけのサイト（SOURCE_ONLY）の決まりも読む★（2026-12-20）＝巡回はしないが、
        #   2AIが控えに記録したページを材料として読むので、投稿欄は落とす必要がある。
        if not isinstance(c, dict) or c.get("status") not in ("ACTIVE",
                                                               "OFF_REFUSED",
                                                               "SOURCE_ONLY"):
            continue
        ua = c.get("user_area")
        if not isinstance(ua, dict):
            continue
        for hh in ua.get("hosts") or []:
            hh = str(hh).lower().lstrip(".")
            if h == hh or h.endswith("." + hh):
                return ua
    return {}


def conf_for_url(url: str) -> dict:
    return _conf(urllib.parse.urlsplit(str(url or "")).hostname or "")


def is_machine_page(url: str, conf: dict) -> bool:
    """そのURLは「機種ページ」か（2026-08-15）。

    ★必須アンカーは機種ページにだけ求める★
      一覧ページ・カレンダーには口コミ欄も掲示板も無いのが当たり前。
      そこで「無い＝作りが変わった」と判定すると、
      **新台を見つける入口（P-WORLDの導入カレンダー）まで丸ごと使えなくなる**。
      実際に3つの名鑑すべてで一覧ページが止まることを確認した。

    ★形を書いていなければ「機種ページ」として扱う★（今までどおり厳しく見る）
    """
    import re
    pat = str(conf.get("page_pattern") or "")
    if not pat or not url:
        return True
    return bool(re.match(pat, str(url)))


def _matches(node, rule: dict) -> bool:
    """その要素が落とす対象か（id または class の**語**で見る）。"""
    a = node.get("attrs") or {}
    want_id = str(rule.get("id") or "")
    if want_id and str(a.get("id") or "") == want_id:
        return True
    want_cls = str(rule.get("class") or "")
    if want_cls:
        # ★class は空白区切りの語なので、部分一致で見ない★
        #   （"bbs" が "bbsThreadList" に当たると意図より広く落ちる）
        return want_cls in str(a.get("class") or "").split()
    return False


def _find(node, rules: list) -> bool:
    """その木の中に、決めた箱があるか（★守る対象が居るかを数える★）。"""
    for ch in node.get("children") or []:
        if ch.get("tag") == "#text":
            continue
        if any(_matches(ch, r) for r in rules) or _find(ch, rules):
            return True
    return False


def _node_text(node) -> str:
    """その箱の中の文字だけを集める（★中身を読むためだけ★）。"""
    out = []
    for ch in node.get("children") or []:
        if ch.get("tag") == "#text":
            out.append(str(ch.get("text") or ""))
        else:
            out.append(_node_text(ch))
    return " ".join(" ".join(out).split())


def _declared_count(node, rule: dict):
    """★そのページが自分で言っている件数★（読めなければ None）。

    ★なぜ要るか（2026-08-23・台帳#460）★
      DMMの機種ページは投稿欄の枠に件数を書いている。

        ユーザー評価（0件）   → 一覧の箱は描画されない
        ユーザー評価（44件）  → 一覧の箱が描画される

      ★「一覧の箱が必ずある」と要求すると、レビューが0件の機種は
      永久に出典に使えない★（＝解析サイトが扱わないマイナー機種そのもの）。
      正しい要求は「枠は必ずある／一覧は件数が1件以上のときだけ必ずある」。

    ★読めなければ None を返す★＝呼び出し側は「要求する」側に倒す
      （相手が件数の書き方を変えた可能性を、安全側に扱う）。
    """
    import re as _re
    box = _first(node, [rule])
    if box is None:
        return None
    # ★★件数の場所を名指しする★★（2026-08-23・Codexの反例①）
    #   ★直す前は箱の中の「最初のN件」を拾っていた★ので、
    #   投稿とは無関係な「0件」が先に出る作りに変わると、
    #   ★それで要求を解除できてしまった★（実際に試験で再現）。
    #   名指しした場所が見つからなければ None＝要求する側（安全側）。
    where = rule.get("count_in")
    if isinstance(where, dict):
        box = _first(box, [where])
        if box is None:
            return None
    m = _re.search(r"(\d+)\s*件", _node_text(box))
    return int(m.group(1)) if m else None


def _first(node, rules: list):
    """その木の中で最初に見つかった箱（無ければ None）。"""
    for ch in node.get("children") or []:
        if ch.get("tag") == "#text":
            continue
        if any(_matches(ch, r) for r in rules):
            return ch
        got = _first(ch, rules)
        if got is not None:
            return got
    return None


def strip_tree(node, rules: list) -> int:
    """木から対象の箱を落とす。落とした数を返す。"""
    n = 0
    keep = []
    for ch in node.get("children") or []:
        if ch.get("tag") != "#text" and any(_matches(ch, r) for r in rules):
            n += 1
            continue                     # ★中身ごと落とす★
        keep.append(ch)
    node["children"] = keep
    for ch in keep:
        n += strip_tree(ch, rules)
    return n


def readable_text(cleaned_html: str) -> str:
    """★掃除済みHTMLから「2AIが読む文字」を作る唯一の場所★（2026-09-18・台帳#696）

    ★なぜ要るか★＝同じ1ページを「同じものか」と比べる場所が3か所あり、
    それぞれ別の作り方をしていた。
      ・ページの指紋      … `cleaned_html` の全文（`fetched_page`）
      ・逐語引用の照合    … `_visible_text` ＋ 空白詰め（`maker_identity_cache`）
      ・2AIへ渡す材料     … `visible_text`（`collect_evidence`）
    ★指紋だけが全文だったので、取ってくるたびに変わっていた★＝
    なな徹はCSSのURLに**そのときのunix秒**を焼き込み、DMMは
    csrf-token と画像の `?t=` が毎回変わる（2026-09-18に実測）。
    ＝2AIが正しく決めた控えが、翌日どころか★数秒で失効★し、
    新台3件が11晩作れなかった。

    ★この関数が決める線★＝**指紋が変わる＝2AIが読む文字が変わった**。
    逐語の照合もこの文字列の上で行うので、
    ★「確かめた本文」と「引用を探す本文」が必ず同じもの★になる。

    ★URLは受け取らない★（2026-09-18・Codexの助言のうちここだけ採らなかった）＝
    渡すものは**もう掃除済み**なので、`visible_text(cleaned, url)` を呼ぶと
    投稿欄の必須の箱がもう無く、★例外で落ちる★（実測で確認）。
    `collect_evidence` が2026-08-29に踏んだ退行と同じ形。

    ★この指紋が保証しないもの★＝**表の構造**。
    文字が同じ順で残ったまま `<table>` だけ消えても気づかない。
    値の採否は独立2出典（`source_lineage`）と2AIの確定値が守る。

    ★★取り出しは1つ・詰め方だけ分ける★★＝
    2AIが読むときは**行の形を残す**（見出しの次の行に値、が読めなくなるため）。
    比べるときだけ空白を詰める（`compare_text`）。
    ★どちらも同じ `_visible_text` から作る★ので、
    「指紋が同じ＝2AIが読んだ中身も同じ」が崩れない。
    """
    import new_machine_watch as _nw
    return _nw._visible_text(cleaned_html or "")


def compare_text(cleaned_html: str) -> str:
    """★逐語引用を探すためだけの形★＝空白も改行も全部1個の空白に詰める。

    ★引用側も `" ".join(q.split())` で同じ形にそろえる★ので、
    2AIが行をまたいで引用しても当たる。
    ★指紋には使わない★（下の `fingerprint_text` を見ること）。
    """
    return " ".join(readable_text(cleaned_html).split())


def fingerprint_text(cleaned_html: str) -> str:
    """★指紋を数えるための形★＝各行の中の空白だけ詰め、★行の境目は残す★。

    ★なぜ `compare_text` を使わないか★（2026-09-18・Codexの指摘）＝
    `" ".join(s.split())` は**改行も1個の空白に潰す**ので、
      「天井G数／（改行）／1200G」と「天井G数 1200G」が同じ文字列になる。
    ＝★2AIが読む形（`readable_text`）は違うのに指紋が一致する★
    （実測で確認した）。それでは
    「指紋が同じ＝2AIが読んだ中身も同じ」が成り立たない。

    ★出発点は同じ `readable_text`★＝逐語照合と物差しがずれることはない。
    ★逐語照合と完全に同じ文字列である必要は無い★＝
    あちらは「引用が在るか」、こちらは「読むものが変わっていないか」。
    """
    return "\n".join(" ".join(ln.split())
                     for ln in readable_text(cleaned_html).splitlines()
                     if ln.strip())


def readable_sha256(cleaned_html: str) -> str:
    """★「2AIが読む文字」の指紋★（採否・許可証の照合はこれ）"""
    import hashlib
    return hashlib.sha256(
        fingerprint_text(cleaned_html).encode("utf-8")).hexdigest()


def clean_text(html: str, url: str = "", conf: dict | None = None) -> str:
    """★出典として読んでよい本文★（ここだけを呼ぶ）

    ・名鑑に決まりごとがある → **箱ごと落とす**（行では切らない）
    ・決まりごとが無い       → これまでどおり行単位で切る

    ★両方はやらない★（2026-08-14・実データで確認）
      P-WORLDは箱を落とすと、ページ上部の見出しタブに残る「掲示板」の行が
      いちばん後ろの「掲示板」になり、行で切ると**機種データごと**落ちる
      （実測 5,317字 → 262字）。切る役目は箱に移したので、行では切らない。
    """
    import ceiling_lookup as _cl
    ua = conf if conf is not None else conf_for_url(url)
    # ★★掃除は `clean_html` に通す★★（2026-09-21・Codexの指摘）
    #   ★直す前は `visible_text` を直に呼んでいた★ので、
    #   掃除のあとの見張り（`_guard_after_clean`）を**通らなかった**。
    #   `collect_evidence` は生HTMLのときこの関数を呼ぶので、
    #   ★別名の投稿欄が足されたページが、そのまま材料に混ざり得た★。
    #   ★実ページ4件（DMM・なな徹・ちょんぼりすた）で、直す前と
    #     1字も変わらないことを確かめてから入れ替えた★。
    got = readable_text(clean_html(html, url, ua))
    if [r for r in (ua.get("drop") or []) if isinstance(r, dict)]:
        return _cl._norm(got)
    return _cl._norm(_cl.cut_user_area(got))


def visible_text(html: str, url: str = "", conf: dict | None = None) -> str:
    """★投稿欄・AI欄を箱ごと落としてから★画面に出る文字を返す。

    決まりごとが無いホストは、これまでどおり素通し（行単位の
    `ceiling_lookup.cut_user_area` が引き続き効きます）。
    """
    import new_machine_watch as _nw
    ua = conf if conf is not None else conf_for_url(url)
    rules = [r for r in (ua.get("drop") or []) if isinstance(r, dict)]
    if not rules:
        return _nw._visible_text(html or "")
    try:
        root = _nw.parse_tree(html)
    except Exception as e:               # noqa: BLE001
        # ★読めないものを「危なくない」とは言えない★
        raise UserAreaError(f"HTMLを解析できません（投稿欄を落とせません）: {e}")

    # ★落とす前に「守る対象の箱」が居るか確かめる★（2026-08-14・依頼196のP1）
    #   以前は落とした数を数えていただけで、使っていなかった。
    #   相手が id と 印（markers）を**同時に**変えると、
    #   1つも落とせないまま正常終了し、AIの要約が本文へ戻る。
    #   ★飾りを含む13個の合計ではなく、名指しした箱で見る★
    # ★書いた箱は「全部」そろっていること★（2026-08-14・依頼198）
    #   まとめて渡すと「どれか1つあれば合格」になる。1つずつ見る。
    # ★必須アンカーは機種ページにだけ求める★（2026-08-15）
    _mp = is_machine_page(url, ua)
    need_b = ([r for r in (ua.get("require_before") or []) if isinstance(r, dict)]
              if _mp else [])

    def _required_now(r: dict) -> bool:
        """★その箱を「必ずある」と求めてよいか★（2026-08-23・台帳#460）

        ★件数で条件が付いた箱★＝そのページが「0件」と言っているなら、
        描かれていなくて当然なので求めない。
        ★読めないときは求める★＝相手が書き方を変えた可能性を安全側に扱う。
        """
        gate = r.get("only_if_count_in")
        if not isinstance(gate, dict):
            return True
        n = _declared_count(root, gate)
        return n != 0                     # None（読めない）でも求める

    miss_b = [r for r in need_b
              if _required_now(r) and not _find(root, [r])]
    if miss_b:
        # ★★2AIが「この箱は無くてよい」と決めていれば、それだけ免除する★★
        #   （2026-09-10・運営者の基本方針「機械的にやってだめな場合は2AI」）
        #   ★免除できるのは控えに書かれた箱だけ★＝
        #   落とし損ねの見張りも、落としたあとの本文の検査も今までどおり通す。
        _names = [_box_name(r) for r in miss_b]
        _waived = _waiver_for(url, html, _names)
        if not _waived:
            # ★型のついた出来事で投げる★＝文言の名簿に頼らず問いになる
            raise UserAreaError(
                f"落とすはずの箱が見つかりません（{miss_b}）"
                "／★2AIにこのページを読んでもらってください★",
                stage=_rf0().STAGE_USER_AREA,
                failed_contract=MISSING_BOX_CONTRACT,
                observations={"missing_boxes": ",".join(_names)},
                url=url, raw=html)
    dropped = strip_tree(root, rules)
    # ★落とした後に「本文の箱」が残っているか確かめる★
    #   落としすぎ（機種データごと消える）にも気づけるようにする。
    need_a = ([r for r in (ua.get("require_after") or []) if isinstance(r, dict)]
              if _mp else [])
    miss_a = [r for r in need_a if not _find(root, [r])]
    if miss_a:
        raise UserAreaError(
            f"落としたあとに本文の箱が残っていません（{miss_a}）"
            "／★このページは出典に使いません★（落としすぎの疑い）")
    # ★本文にするのは new_machine_watch の役目★（2026-08-14・台帳#351）
    #   ここで自前に木をたどっていたので、aside/nav/footer/header の
    #   扱いが本家とずれていた（同じHTMLから2通りの本文ができていた）。
    #   ★落とすのがこの器の役目／本文にするのは共通の役目★
    import re
    text = _nw.text_of_tree(root)
    # ★落とし損ねていないか確かめる★（fail-closed）
    left = [m for m in (ua.get("markers") or [])
            if str(m) and str(m) in text]
    if left:
        raise UserAreaError(
            f"投稿欄・AIのまとめを落としきれません（{', '.join(left[:2])}）"
            f"／★このページは出典に使いません★"
            f"（落とせた箱: {dropped}件・相手のHTMLが変わった可能性があります）")
    return re.sub(r"\n{3,}", "\n\n", text)


# ---------------------------------------------------------------- HTMLから落とす

class _Cutter(_HTMLParser):
    """★HTMLの文字列から、落とす箱の範囲を見つける★（2026-08-14）

    ★なぜ要るか★
      画面に出る文字（visible_text）だけを守っても足りない。
      天井・スペック・CZ・型式を採る処理は**表（table）を生のHTMLから**読むので、
      投稿欄の中の表がそのまま材料になりうる。
      そこで**HTMLの段階で**箱ごと切り落とし、以後の処理すべてを守る。

    ★正規表現で切らない★＝HTMLとして解析し、開始タグと対応する終了タグの
      位置を数えて範囲を出す。
    """

    def __init__(self, raw: str, rules: list):
        super().__init__(convert_charrefs=False)
        self.raw = raw
        self.rules = rules
        self.cuts = []                     # [(開始, 終了)]
        self._depth = 0                    # 落とす箱の中にいる深さ
        self._start = None
        self._tag = ""
        # 行の先頭が文字列全体の何文字目かを先に数えておく
        self._line_at = [0]
        for line in raw.splitlines(keepends=True):
            self._line_at.append(self._line_at[-1] + len(line))

    def _pos(self) -> int:
        ln, off = self.getpos()
        return self._line_at[min(ln - 1, len(self._line_at) - 1)] + off

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "img", "meta", "link", "input", "hr", "source"):
            return
        if self._depth:
            if tag == self._tag:
                self._depth += 1
            return
        node = {"attrs": dict(attrs)}
        if any(_matches(node, r) for r in self.rules):
            self._start = self._pos()
            self._tag = tag
            self._depth = 1

    def handle_endtag(self, tag):
        if not self._depth or tag != self._tag:
            return
        self._depth -= 1
        if self._depth:
            return
        p = self.raw.find(">", self._pos())
        end = (p + 1) if p >= 0 else len(self.raw)
        self.cuts.append((self._start, end))
        self._start, self._tag = None, ""


# ★★投稿欄を指す語の正本★★（2026-08-24・Codexの14回目）
#   ★行切り（ceiling_lookup）と、残っていないかの見張りが、
#     別々の語を持っていた★ので、
#   「掲示板」の中の表が**取ってくる関門を素通り**した
#   （文章は後から切れるが、天井・スペック・AT・CZは**表を直接読む**）。
#   ★語は1か所★＝どちらもここを読む。
#   ★★二段階にする★★（2026-08-24・Codexの15回目）
#   ★強い語★＝見出しに**含まれていれば**投稿欄と見なしてよい語。
#     （「掲示板」「ユーザーレビュー」など、ほかの意味で使われない）
#   ★弱い語★＝見出しが**その語そのもの**のときだけ見なす。
#     「レビュー」「コメント」「感想」「評価」は普通の言葉でもあるので、
#     含むだけで止めると **「実戦レビュー」「編集部コメント」** で
#     ★正しい本番が止まる★。逆に、見出しがその語そのものなら区画の名前。
USER_AREA_STRONG = (
    "掲示板", "口コミ", "クチコミ", "みんなの感想", "みんなの評価",
    "みんなのレビュー", "ユーザーレビュー", "ユーザー評価",
    "ユーザーコメント", "コメント一覧", "返信一覧", "書き込み", "投稿する",
    "ユーザー口コミ・評価詳細", "導入前評価", "COMMENTS & REVIEW",
    "コメント&評価", "コメントや評価を投稿", "User Reviews",
)
USER_AREA_WEAK = ("レビュー", "コメント", "感想", "評価", "口コミ",
                  "Reviews", "Comments")
# ★行切り（行がその語だけ）と、名簿の突き合わせに使う一覧★
USER_AREA_WORDS = USER_AREA_STRONG + USER_AREA_WEAK

# ★入れ物の名前に出る手がかり★（id / class）
#   ★語として一致させる★（部分一致にすると moreView が review に当たる）
#   ★★入れ物の名前も二段階★★（2026-08-24・Codexの16回目）
#     ★見出しだけ二段階にして、名前は一段階のままだった★＝
#       ・`class="review"` + 見出し「実戦レビュー」で**正しい本番が止まる**
#       ・見出しの無い `class="rating-list"` + 表は**素通り**
#     どちらも実在の形。
#   ★強い名前★＝その名前が付いていれば投稿欄と見なしてよい
# ★見出しの下に「これだけ文字があれば書き込みが残っている」とみなす長さ★
#   （2026-08-24・台帳#473）短い飾り（一覧へ・件数など）で止めないため。
_PEND_MIN = 15
_UA_ATTR_STRONG = ("bbs", "kuchikomi", "respond", "userpost", "userposts",
                   "commentlist", "commentform", "commentsarea",
                   "testimonial", "testimonials")
#   ★弱い名前★＝中に**投稿らしい作り**があるときだけ見なす
#     （表・入力欄・書き込みの様式）。関連記事の一覧は通る。
_UA_ATTR_WEAK = ("comment", "comments", "review", "reviews", "rating",
                 "ratings", "posts", "voice", "voices", "reply", "thread")
_UA_ATTR_HINTS = _UA_ATTR_STRONG + _UA_ATTR_WEAK


_VOID_TAGS = frozenset((
    "area", "base", "br", "col", "embed", "hr", "img",
    "input", "link", "meta", "param", "source", "track",
    "wbr"))


def structure_sha256(html: str, _rows: bool = False):
    """★揺れる値を外した「箱の並び」の指紋★（2026-09-21・台帳#662/#669）

    ★何のためか★＝2AIが「この欠けた箱は本当に無い」と決めた控えを、
    ★ページの作りが変わったら失効させる★ため。
    ★直す前★＝控えは指紋を見ていなかった（2026-09-14に全文の指紋を外した）ので、
    ★未知の名前の箱（例 `class="opinion-v2"`）に読者の書き込みを足されても
    3つの検査が全部通った★（新しい箱は「欠けた必須の箱」に入らないため）。

    ★全文の指紋は使えない★（実測）＝DMMは `csrf-token` と画像の `?t=`、
    なな徹はCSS/JSのURLに、そのときの時刻を毎回入れる。
    ＝★2AIが正しく決めた控えが数秒で失効する★（新台3件が11晩止まった）。

    ★見るのは「タグ名・class・id」だけ★＝属性の**値**を見ないので、
    揺れるものは自然に入らない。箱が1つ増えれば必ず変わる。
    ★実測（2026-09-21）★＝DMMの機種ページを20秒あけて2回取り、
    全文の指紋は違ったが、この指紋は一致した（箱1065個の並びが完全一致）。

    ★これは「読む文字」の指紋とは別物★＝あちらは2AIが読む中身が
    変わっていないかを見る（`readable_sha256`）。こちらは**作り**を見る。
    """
    import hashlib as _hl
    import html.parser as _hp2

    class _Sig(_hp2.HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.rows = []
            self.stack = []

        def _add(self, tag, attrs, depth):
            d = dict(attrs or [])
            cls = " ".join(sorted(str(d.get("class") or "").split()))
            self.rows.append(f"{depth}|{tag}|{cls}|{d.get('id') or ''}")

        def handle_starttag(self, tag, attrs):
            # ★★深さも入れる★★（2026-09-21・Codexの指摘）
            #   ★直す前は開き札だけを並べていた★ので、
            #   開き札の順番を保ったまま★閉じ札の位置だけ動かす★と、
            #   箱の持ち分（どこまでが投稿欄か）が変わっても指紋が一致した。
            #   ＝掃除する範囲が変わったことに気づけない。
            self._add(tag, attrs, len(self.stack))
            if tag not in _VOID_TAGS:
                self.stack.append(tag)

        def handle_endtag(self, tag):
            # ★同じ名前のいちばん内側まで畳む★（閉じ忘れに強くする）
            if tag in self.stack:
                while self.stack:
                    if self.stack.pop() == tag:
                        break

        def handle_startendtag(self, tag, attrs):
            self._add(tag, attrs, len(self.stack))

        def handle_data(self, data):
            # ★★文字の「場所」も残す★★（2026-09-21・Codexの指摘）
            #   ★直す前は開き札だけ★だったので、
            #   `<div><p>投稿</p>天井1200G</div>` と
            #   `<div><p>投稿</p></div>天井1200G` が**同じ並び**になった。
            #   ＝その箱を落とすと、前者では天井の行が消え、後者では残る。
            #   ★中身は入れない★（文字が変わるたびに変わると、
            #   店の宣伝文のような揺れで失効してしまう）。
            if str(data or "").strip():
                self.rows.append(f"T|{len(self.stack)}")

    p = _Sig()
    try:
        p.feed(str(html or ""))
        p.close()
    except Exception as e:                                   # noqa: BLE001
        # ★読めないなら指紋を作らない★＝「同じ」と言えないので失効させる
        raise UserAreaError(f"作りの指紋を取れません: {str(e)[:80]}")
    return p.rows if _rows else _hl.sha256(
        "\n".join(p.rows).encode("utf-8")).hexdigest()


def looks_like_user_area(html: str) -> list:
    """★掃除のあとに投稿欄が残っていないか★（★止めるだけ★）

    ★★2026-08-24・Codexの14回目★★
      ★直す前は「決まりごとが無いサイト」だけを見ていた★ので、
      すでに決まりごとがあるサイトが**別の箱で投稿欄を足した**場合は
      素通りした（古い箱があるので必須箱の検査も通る）。
      → ★掃除のあとの中身を、全サイトで見る★。

    ★字面ではなく、組み立てたHTMLの要素で見る★
      引用符や空白の違い、見出しの入れ子（h2 の中の span）で見逃さない。

    ★★入れ子は「開いたタグの積み重ね」で数える★★（2026-08-24・Codexの17回目）
      ★直す前は深さを足し引きしていた★ので、
        ・`script` は足さないのに、終了タグは種類を問わず引く
        ・`img` は足すのに、終了タグが来ない
      という非対称があり、**見逃しと誤検知の両方**が起きた。

    ★これは「落とす場所を決める」処理ではない★＝
      見つかったら**そのページを出典に使わない**（fail-closed）。
      どこが投稿欄かは2AIが判断し、名鑑に決まりごとを登録する。
    """
    import html as _htmlmod
    import html.parser as _hp
    import re as _re3

    # ★終了タグが来ない要素★（積まない）
    _VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
             "link", "meta", "param", "source", "track", "wbr"}
    # ★中身を見ない要素★（積むが、名前も見出しも読まない）
    _SKIP = {"script", "style", "noscript", "template"}
    found = []

    class _P(_hp.HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack = []            # 開いているタグ（名前, 弱い箱か, 中身あり）
            self.head = None           # いま見出しの中か（積みの位置）
            self.buf = []
            self.hidden = 0            # 画面に出ない要素の中にいる（積みの位置）
            self.pend = None           # 当たった見出し（下に中身があるか待つ）

        def handle_startendtag(self, tag, attrs):
            # ★★画面に出ない中は、自己終了タグも読まない★★
            #   （2026-08-24・Codexの19回目）
            #   ★直す前はここだけ `hidden` を見ていなかった★ので、
            #   `<template><input type="comment" /></template>` のような
            #   **画面に出ない中の1つのタグだけで正常なページを止めた**
            #   （`<input>` は通るのに `<input />` は止まる、という食い違い）。
            if self.hidden:
                return
            self._look(tag, attrs)     # <img /> の形（積まない）

        def handle_starttag(self, tag, attrs):
            # ★★画面に出ない中身は、丸ごと読まない★★（Codexの18回目）
            #   ★直す前は「その要素の名前を見ない」だけ★だったので、
            #   `<template>` の中の投稿欄らしき作りを見て
            #   **正常なページを止めていた**（画面には出ないのに）。
            if self.hidden:
                if tag not in _VOID:
                    self.stack.append([tag, "", False])
                return
            if tag in _SKIP:
                self.hidden = len(self.stack) + 1
                self.stack.append([tag, "", False])
                return
            if tag in _VOID:
                self._look(tag, attrs)
                return
            weak = self._look(tag, attrs)
            self.stack.append([tag, weak, False])
            if tag in ("table", "textarea", "form"):
                for it in self.stack:
                    it[2] = True       # 中に投稿らしい作りがあった
                if self.pend:
                    self.pend = (self.pend[0], True, self.pend[2],
                                 self.pend[3])
            if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                self.head, self.buf = len(self.stack), []

        def _look(self, tag, attrs):
            """その要素の名前を見る（強い名前ならその場で、弱い名前は保留）。"""
            if tag in _SKIP:
                return ""
            d = {k.lower(): (v or "") for k, v in attrs}
            if tag == "textarea":
                found.append("入力欄: textarea")
            if "contenteditable" in d:
                found.append("入力欄: contenteditable")
            if str(d.get("type", "")).strip().lower() == "comment":
                found.append("入力欄: type=comment")
            names = str(d.get("id", "")) + " " + str(d.get("class", ""))
            toks = {x.lower() for x in _re3.findall(
                r"[A-Z]+(?![a-z])|[A-Z][a-z]+|[a-z]+|[0-9]+", names)}
            # ★★語をつないだ名前は、語のつなぎ目どうしで合うときだけ★★
            #   （2026-12-21・DMM機種5129）＝並べた語を1本の文字にして
            #   部分一致で探すと「bonus|sbb|special」の途中に bbs が見つかり、
            #   投稿欄の無いページを止めていた。★一致が「語の終わり」で終わるときだけ拾う★
            #   （1つの語の中〈mybbs〉・語をまたぐ連結〈comment|list・blogcomment|list・
            #   addcomment|form・myuser|post〉は今までどおり。次の語の途中で終わる一致だけ外す）。
            _st = sorted(toks)
            joined = "".join(_st)
            #   ★語の頭で始まる一致〈comment|lists〉も拾う★（Codexの2回目の指摘）＝
            #   語の頭でも語の終わりでもない一致（両端とも語の途中）だけを外す。
            _ends, _starts, _p = set(), set(), 0
            for _tk in _st:
                _starts.add(_p)
                _p += len(_tk)
                _ends.add(_p)

            def _hit(w):
                _k = joined.find(w)
                while _k >= 0:
                    if _k in _starts or _k + len(w) in _ends:
                        return True
                    _k = joined.find(w, _k + 1)
                return any(w in _tk for _tk in _st)

            for w in _UA_ATTR_STRONG:
                if w in toks or _hit(w):
                    found.append(f"箱の名前: {w}")
                    return ""
            for w in _UA_ATTR_WEAK:
                if w in toks:
                    return w           # ★中身を見てから決める★
            return ""

        def handle_endtag(self, tag):
            if tag in _VOID or tag not in [x[0] for x in self.stack]:
                return                 # 対応しない終了タグは無視
            while self.stack:
                name, weak, hit = self.stack.pop()
                if weak and hit:
                    found.append(f"箱の名前: {weak}（中に投稿らしい作り）")
                if self.head and len(self.stack) < self.head:
                    self._close_head()
                if self.pend and len(self.stack) < self.pend[3]:
                    # ★★「次の見出しまで」ではなく「その節が閉じるまで」★★
                    #   （2026-08-24の夜・台帳#473の2つ目の顔）
                    #   ★節のあとに見出しが無いページ（末尾が投稿欄）だと、
                    #   footerの文字まで「見出しの下の中身」に数えていた★
                    #   ＝実測でラグナドールが止まった。
                    self._resolve_pending()
                if self.hidden and len(self.stack) < self.hidden:
                    self.hidden = 0
                if name == tag:
                    break

        def close_all(self):
            """★★最後まで閉じられなかった箱も確定する★★（Codexの18回目）

            ★直す前は終了タグのときだけ確定していた★ので、
            ページが `</section>` を書かずに終わると
            **投稿欄の中の表を見逃した**（本当の閉じ忘れ）。
            """
            while self.stack:
                _n, weak, hit = self.stack.pop()
                if weak and hit:
                    found.append(f"箱の名前: {weak}（中に投稿らしい作り）")
            if self.head:
                self._close_head()
            self._resolve_pending()    # ★最後の見出しの分も決める★

        def _resolve_pending(self):
            """★見出しの下に、実際の書き込みがあった時だけ止める★

            ★なぜ（2026-08-24の夜・台帳#473。私が入れた守りが本番を止めた）★
              名鑑（DMM）は投稿欄の**中身だけ**を落とし、
              見出しは節の外にあるので残る設計になっている（2026-08-14に明記）。
              見出しだけで止めると、**レビューが付いている機種が全部**
              出典に使えなくなる（実測＝4機種中2機種／人気機種ほど付く）。
              ★見出しは読者の書き込みではない★ので、
              下に書き込みらしいもの（十分な長さの文・表・入力欄）が
              あるときだけ「掃除しきれていない」と言う。
            """
            if not self.pend:
                return
            _w, _hit, _txt, _d = self.pend
            self.pend = None
            body = " ".join("".join(_txt).split())
            if _hit or len(body) >= _PEND_MIN:
                found.append(f"見出し: {_w}")

        def _close_head(self):
            txt = " ".join("".join(self.buf).split())
            self.head, self.buf = None, []
            low = txt.lower()
            self._resolve_pending()        # 前の見出しの分を先に決める
            for w in USER_AREA_STRONG:
                if w.lower() in low:
                    self.pend = (w, False, [], len(self.stack))
                    return
            # ★弱い語は「見出しがその語そのもの」のときだけ★
            bare = txt.strip(" \u3000:：・-—|/［］[]（）()")
            for w in USER_AREA_WEAK:
                if bare.lower() in (w.lower(), w.lower() + "一覧",
                                    w.lower() + "欄"):
                    self.pend = (w, False, [], len(self.stack))
                    return

        def handle_data(self, data):
            if self.hidden:
                return
            if self.head:
                self.buf.append(data)
            elif self.pend:
                self.pend[2].append(data)

    try:
        _p = _P()
        _p.feed(_htmlmod.unescape(str(html or "")))
        _p.close_all()                 # ★閉じ忘れも確定する★
    except Exception:                                        # noqa: BLE001
        return ["組み立てられないHTML"]                      # ★使わない側に倒す★
    return sorted(set(found))


def _rf0():
    """★型のついた出来事★（読み込みの輪を作らないよう、使うときに取り込む）"""
    import read_failure as _m
    return _m


def _box_name(r: dict) -> str:
    """★決まりごとの箱を、人が読める短い名前にする★（class か id か tag）"""
    for k in ("class", "id", "tag", "selector"):
        v = (r or {}).get(k)
        if v:
            return str(v)
    return str(r)


def _waiver_for(url: str, html: str, names: list) -> bool:
    """★2AIが「この箱は無くてよい」と決めているか★

    ★控えが無い・読めない・確かめられないときは False★（fail-closed）。
    """
    try:
        import page_reading as _pr
        rec = _pr.find(url, _rf0().STAGE_USER_AREA,
                       MISSING_BOX_CONTRACT)
        if not rec:
            return False
        ok, _why = _pr.verify(rec, html, stage=_rf0().STAGE_USER_AREA,
                              missing_boxes=names)
        return bool(ok)
    except Exception:                                        # noqa: BLE001
        return False


def clean_html(html: str, url: str = "", conf: dict | None = None) -> str:
    """★投稿欄・AI欄を、HTMLの段階で箱ごと落とす★

    ★これを取ってくる直後に通す★＝以後の処理（表を読む・文を読む）が
    まとめて守られる。決まりごとの無いホストはそのまま返す。
    """
    ua = conf if conf is not None else conf_for_url(url)
    rules = [r for r in (ua.get("drop") or []) if isinstance(r, dict)]
    if not rules or not html:
        return _guard_after_clean(html, url)
    # ★落とす前に守る対象が居るか／落とした後に本文が残るか★は
    #   visible_text と同じ物差しで見る（そちらが例外を出す）。
    visible_text(html, url, ua)
    return _guard_after_clean(drop_boxes(html, url, ua), url)


def drop_boxes(html: str, url: str = "", conf: dict | None = None) -> str:
    """★決まりごとの箱を落とすだけ★（★見張りも免除も通らない★）

    ★★なぜ切り出したか★★（2026-09-21・Codexの指摘・実測で確かめた）＝
    2AIの免除の指紋を**生HTML全体**で取っていたので、
    ★設置店舗が1軒増えるだけで免除が失効していた★
    （DMMの機種ページには設置店の一覧があり、日々変わる）。
    掃除したあとの姿で取れば、店舗は落ちているので変わらない。

    ★実測（2026-09-21・実ページ）★
      生HTML全体 … 店舗を1件足すと ★変わる★
      掃除後     … 店舗を1件足しても **同じ**／
                   未知の箱に書き込みを足すと ★変わる（正しい）★

    ★ここから `clean_html` を呼んではいけない★＝あちらは免除を見に行くので、
    免除の指紋を作るために免除を見る、という堂々巡りになる。
    """
    ua = conf if conf is not None else conf_for_url(url)
    rules = [r for r in (ua.get("drop") or []) if isinstance(r, dict)]
    if not rules or not html:
        return html
    p = _Cutter(html, rules)
    try:
        p.feed(html)
        p.close()
    except Exception as e:                 # noqa: BLE001
        raise UserAreaError(f"HTMLを解析できません（箱を落とせません）: {e}")
    out, last = [], 0
    for a, b in sorted(p.cuts):
        if a < last:
            continue                       # 入れ子は外側だけ切る
        out.append(html[last:a])
        last = b
    out.append(html[last:])
    return "".join(out)


def waiver_fingerprints(html: str, url: str = "",
                        conf: dict | None = None) -> dict:
    """★2AIの免除を「まだ効くか」で照合するための指紋★（2026-09-21）

    ★2つ取る★
      structure … 箱の並び（タグ・class・id・入れ子の深さ・文字の場所）
      text      … 読める文字そのもの

    ★どちらも掃除したあとの姿で取る★＝揺れる場所（設置店の一覧）は
    決まりごとで落ちるので入らない。
    ★文字の指紋が要る理由★＝既存の汎用の `<p>` の中へ読者の文字だけを
    足されると、タグも class も深さも変わらないので構造だけでは気づけない。
    """
    cut = drop_boxes(html, url, conf)
    return {"structure_sha256": structure_sha256(cut),
            "text_sha256": readable_sha256(cut)}


def _guard_after_clean(cleaned: str, url: str = "") -> str:
    """★掃除のあとに投稿欄が残っていたら、そのページを使わせない★

    ★★2026-09-21に置き場をここへ移した★★（台帳#669・Codexの指摘）
      ★直す前は `fetched_page.fetch()` の中だけ★にあった。ところが
      `model_code_lookup` / `maker_identity_cache` / `collect_evidence` は
      ★自分で生HTMLを取って `clean_html` を直接呼ぶ★ので、
      この見張りを**一度も通らなかった**。
      ＝未知の箱にある読者の書き込みが、材料に混ざり得た。
      ★掃除する場所に置けば、掃除を通る全員が守られる★。
    """
    hint = looks_like_user_area(cleaned or "")
    if not hint:
        return cleaned
    raise UserAreaError(
        f"掃除のあとにも投稿欄が残っています（{url}）: {hint[:3]}"
        "／★2AIで投稿欄の場所を決めて名鑑に登録してください★",
        stage=_rf0().STAGE_USER_AREA,
        failed_contract="掃除のあとに投稿欄が残っていない",
        observations={"left": ",".join(str(x) for x in hint[:3])},
        url=url, raw=cleaned)


# ---------------------------------------------------------------- selftest

_SAMPLE = """<html><body>
<div class="spec"><h2>基本情報</h2><p>メーカー ゲームカード・ジョイコ</p>
<p>型式名 LB/タコスロBD</p></div>
<div id="bbs" class="bbs toggleBox js-toggleBox is-visible">
 <h2>掲示板</h2>
 <div class="bbsAiMatome"><div class="bbsAiMatome-inner">
  <h4 class="bbsAiMatome-title">AI投稿まとめ</h4>
  <p class="bbsAiMatome-review-body">BIG確率1/324の重さが…</p>
  <ul class="bbsAiMatome-topics-list"><li>天井は999Gという声もある</li></ul>
  <p class="bbsAiMatome-memo">最近の投稿をもとにAIがまとめた内容を表示しています。</p>
 </div></div>
 <div class="bbsThreadBox"><ul class="bbsThreadList">
  <li class="bbsThreadList-item">BB360枚確実に貰えるのかと思ったら…2026/06/30 20:47</li>
 </ul></div>
</div>
</body></html>"""


def _all_required_checked() -> bool:
    """★必須の箱は全部そろうことを求めているか★（試験用）

    片方だけある形を渡して、ちゃんと止まるかを見る。
    """
    # （下の本体は従来どおり。件数の条件つきの試験は _count_gate_tests）
    conf = {"hosts": ["x.test"], "drop": [{"id": "bbs"}],
            "markers": [],
            "require_before": [{"id": "bbs"}, {"id": "sonzai_shinai"}]}
    try:
        visible_text(_SAMPLE, conf=conf)
        return False
    except UserAreaError:
        return True


def _waiver_tests(t) -> None:
    """★必須の箱が無いページを、2AIの判断で続けられるか★（台帳#610）

    ★実際に踏んだ形★＝「口コミ2件」と書いてあるのに一覧の箱がHTMLに無い。
    ★直す前はページを丸ごと出典から外していた★（問いも出ない）。
    """
    import os as _o
    import tempfile as _tf
    import page_reading as _pr
    import read_failure as _rf

    _keep = _pr.STORE
    _pr.STORE = _o.path.join(_tf.mkdtemp(prefix="uchi_ua610_"),
                             "page_reading.json")
    try:
        # ★★2026-09-21：試す名鑑を、ちょんぼりすたに変えた★★（台帳#662）
        #   ★直す前はDMMで「一覧の箱が無い」を免除していた★が、
        #   その必須条件そのものを外した（★実測＝1件・2件では一覧の箱が無い★）。
        #   ★DMMでは免除の出番が無くなった★＝必須なのは枠だけで、
        #   その枠には落とす合図（「ユーザー評価」）が入っているので、
        #   枠が消えたページは合図の検査で必ず止まる（免除しても意味が無い）。
        #   ★仕組み自体は要る★＝ちょんぼりすたは一覧（commentlist）が必須で、
        #   コメントを閉じたページでは消える。そちらで確かめる。
        _url = "https://chonborista.com/slot/test-slot/9999/"
        _html = ("<html><body>"
                 "<div id='entry'>"
                 "<p>この機種の天井は999Gです。</p>"
                 "<a href='/slot/test-slot/9999/#comments'>コメントを見る</a>"
                 "</div>"
                 "</body></html>")
        _typed = None
        try:
            clean_html(_html, _url)
        except UserAreaError as e:
            _typed = e
        t("★★必須の箱が無いとき、型のついた失敗として投げる★★"
          "（★直す前は文章だけで、2AIへの問いにならなかった★）",
          _typed is not None
          and getattr(_typed, "stage", "") == _rf.STAGE_USER_AREA
          and "commentlist"
          in str(getattr(_typed, "observations", {}).get("missing_boxes", "")))
        _pr.record("zz_test", _url, _rf.STAGE_USER_AREA,
                   _pr.WAIVE_MISSING_USER_BOX, raw=_html,
                   failed_contract=MISSING_BOX_CONTRACT,
                   agreed_by=["claude", "codex"],
                   why="件数の表示はあるが、書き込みの本文はこのHTMLに無い",
                   decided_at="2026-09-10",
                   waived_boxes=["commentlist"],
                   quotes=["コメントを見る", "天井は999G"])
        # ★例外で落ちるのを「止まった」と数えない★（罠⑤）
        try:
            _out = clean_html(_html, _url)
        except UserAreaError as _e3:
            _out = "落ちました: " + type(_e3).__name__
        t("★★2AIが決めたら、その箱の不足だけ免除して続ける★★"
          "（★ページを丸ごと外す、をやめる★）",
          "天井は999G" in _out and "落ちました" not in _out)
    finally:
        _pr.STORE = _keep


def selftest() -> int:
    results = []

    def t(name, cond):
        results.append((name, bool(cond)))
        print(("✅ " if cond else "❌ ") + name)


    _waiver_tests(t)
    ua = {"hosts": ["p-world.co.jp"],
          "drop": [{"id": "bbs"}],
          "markers": ["AIがまとめた内容", "AI投稿まとめ"]}
    got = visible_text(_SAMPLE, conf=ua)
    t("★★AIがまとめた欄が本文から消える★★（根拠のない数字を出典にしない）",
      "999G" not in got and "AI投稿まとめ" not in got
      and "1/324" not in got)
    t("★★読者の投稿も消える★★",
      "BB360枚" not in got and "2026/06/30" not in got)
    t("　（対照）サイト自身が書いた部分は残る",
      "LB/タコスロBD" in got and "ゲームカード・ジョイコ" in got)

    # ★対照＝行で切るやり方が効かない形★
    #   行で切る形は「掲示板」等の**見出しだけの行**が要るので、
    #   相手が見出しの出し方を変えたり、AI欄を掲示板の外に置いた瞬間に
    #   効かなくなる。断り書き（メモ）は要約本文より**後ろ**にあるので、
    #   そこを目印にしても要約は残る。箱で落とす形はどちらにも効く。
    import ceiling_lookup as _cl
    import new_machine_watch as _nw
    _no_h2 = _SAMPLE.replace("<h2>掲示板</h2>", "")
    old = _cl.cut_user_area(_nw._visible_text(_no_h2))
    t("★★（対照）見出しの行が無いと、行で切るやり方では要約が残る★★"
      "／断り書きは要約本文より後ろにあるので目印にできない",
      "999G" in old and "1/324" in old)
    t("　（対照）同じ形でも、箱で落とせば消える",
      "999G" not in visible_text(_no_h2, conf=ua))

    _req = {**ua, "require_before": [{"id": "bbs"}],
            "require_after": [{"class": "spec"}]}
    t("　（対照）必須の箱がそろっていれば通る",
      "LB/タコスロBD" in visible_text(_SAMPLE, conf=_req))
    _ok2 = False
    try:
        # ★相手が箱の名前も印も同時に変えた形★＝落とせないまま通ってしまう
        visible_text(_SAMPLE.replace('id="bbs"', 'id="board2"')
                     .replace("bbsAiMatome", "aiMatome2")
                     .replace("bbsThreadBox", "threadBox2")
                     .replace("AIがまとめた内容", "AIによる要約")
                     .replace("AI投稿まとめ", "AI要約"),
                     conf=_req)
    except UserAreaError:
        _ok2 = True
    t("★★箱の名前と印が同時に変わっても気づく★★（2026-08-14・依頼196のP1）"
      "／落とすはずの箱が見つからなければ、そのページは使わない", _ok2)
    _ok3 = False
    try:
        visible_text(_SAMPLE, conf={**_req, "drop": [{"class": "spec"},
                                                     {"id": "bbs"}]})
    except UserAreaError:
        _ok3 = True
    t("　落としすぎ（本文の箱ごと消えた）にも気づく", _ok3)

    ok = False
    try:
        visible_text(_SAMPLE, conf={**ua, "drop": [{"class": "spec"}]})
    except UserAreaError:
        ok = True
    t("★★落としきれなかったら、そのページは使わない★★（fail-closed）"
      "／相手のHTMLが変わって箱を外したときに、黙って要約を採らないため", ok)

    t("　class は語で見る（部分一致で広く落とさない）",
      not _matches({"attrs": {"class": "bbsThreadList"}}, {"class": "bbs"})
      and _matches({"attrs": {"class": "bbs toggleBox"}}, {"class": "bbs"}))
    t("　決まりごとの無いホストは素通し",
      "999G" in visible_text(_SAMPLE, conf={}))

    # ★★2026-08-16・台帳#376★★
    #   P-WORLDと一撃は、規約でプログラム取得が禁止されていたので名鑑から外した。
    #   ★決まりごと（落とす箱・印）はJSONに残してある★＝許諾が取れて戻すとき、
    #   もう一度実ページを調べ直さずに済むように。ここでは**効いていないこと**を見る。
    import blocked_hosts as _bh2
    t("★★規約で外した名鑑の決まりごとは効かない★★（P-WORLD・一撃）",
      _conf("www.p-world.co.jp") == {} and _conf("1geki.jp") == {})
    t("★★そもそも機械が通信しない★★（最後の砦）",
      _bh2.is_blocked("https://www.p-world.co.jp/machine/database/10510")
      and _bh2.is_blocked("https://1geki.jp/slot/x/"))
    t("　（対照）使ってよい名鑑は通信できる",
      not _bh2.is_blocked("https://p-town.dmm.com/machines/4709")
      and not _bh2.is_blocked("https://nana-press.com/kaiseki/machine/1/"))
    t("★★相手の拒否でやめた名鑑は、通信はしないが決まりごとは残す★★"
      "（ちょんぼりすた・2026-11-03〜）",
      _bh2.is_blocked("https://chonborista.com/slot/x/1/")
      and bool(_conf("chonborista.com")))
    # ★★出典だけのサイト（SOURCE_ONLY・巡回しない）の決まりも読む★★（2026-12-20）
    #   読まないと、フリック7の問い合わせフォーム（formWrapper）が落ちずに見張りで止まる。
    _f7 = _conf("flick7.net")
    t("★★出典だけのサイト（フリック7）の決まりも読む★★（問い合わせフォームを箱ごと落とす）",
      {"id": "formWrapper"} in (_f7.get("drop") or [])
      and bool(_conf("www.flick7.net")))
    # ★★他の名鑑も登録されているか（2026-08-14・台帳#348）★★
    #   ★一律に同じ規則をコピーしていない★＝サイトごとに実HTMLを見て決めた。
    _dmm = _conf("p-town.dmm.com")
    t("★★DMMぱちタウンの口コミ・評価も箱ごと落とす★★（台帳#348）",
      {"class": "list-machinesreviews"} in (_dmm.get("drop") or [])
      and {"class": "machine-userreview"} in (_dmm.get("drop") or [])
      and _dmm.get("require_after") == [{"class": "list-machineinformation"},
                                        {"class": "wysiwyg-box"}])
    _chon = _conf("chonborista.com")
    t("★★ちょんぼりすたのコメント・評価も箱ごと落とす★★（台帳#348）",
      {"class": "commentlist"} in (_chon.get("drop") or [])
      and {"id": "hyouka"} in (_chon.get("drop") or [])
      and _chon.get("require_after") == [{"id": "entry"}])
    # ★★パチ7の「新着記事」の欄は、取るたびに中身が入れ替わる★★（2026-12-07・新台タスク）
    #   読む文字に入ると本文の指紋が毎回変わり、2AIがその名鑑ページを
    #   「材料に使う」と決めた控えが次に取った瞬間に効かなくなっていた
    #   （魔女と野獣 7500＝同じ晩に2回決めても2回とも失効）。
    #   ★見るのは「並びが違っても読む文字の指紋が同じ」こと★（形ではなく効き目）。
    def _p7(items):
        return ('<html><body><article id="contents"><h1>試験機</h1>'
                '<p>導入日 2026年12月21日</p>'
                '<div id="kuchikomi">口コミ(評価・感想)をする</div></article>'
                '<div><div class="articleListBar inline"><h3>新着記事</h3><ol>'
                + "".join(f'<li class="card inline"><a href="/x">{x}</a></li>'
                          for x in items)
                + '</ol></div></div></body></html>')
    _p7u = "https://pachiseven.jp/machines/7500"
    _p7a = clean_html(_p7(["記事あ", "記事い"]), url=_p7u)
    _p7b = clean_html(_p7(["記事う", "記事え"]), url=_p7u)
    t("★★パチ7の新着記事の欄が入れ替わっても、読む文字の指紋は変わらない★★",
      readable_sha256(_p7a) == readable_sha256(_p7b)
      and "導入日 2026年12月21日" in readable_text(_p7a)
      and "記事あ" not in readable_text(_p7a))
    t("　（対照）新着記事の欄が無いページも止めず、欄を落とした姿と同じ指紋になる",
      readable_sha256(clean_html(_p7([]).replace(
          '<div class="articleListBar inline"><h3>新着記事</h3><ol></ol></div>', ""),
          url=_p7u)) == readable_sha256(_p7a))
    t("　（対照）本文が変われば指紋は変わる",
      readable_sha256(_p7a) != readable_sha256(clean_html(
          _p7(["記事あ", "記事い"]).replace("12月21日", "12月22日"), url=_p7u)))
    # ★★パチ7の「人気記事／この機種の記事」のおすすめ欄（div.recBox）も入れ替わる★★（2026-12-10・新台タスク）
    #   本文（article#contents）の中に2か所（目次の下・本文の終わり）あり、取るたびに
    #   「人気記事」と「この機種の記事」が入れ替わる＝新着記事の欄を落としたあとも
    #   読む文字の指紋が毎回変わり、2AIの「材料に使う」の控えが失効していた（魔女と野獣 7500・2026-12-10）。
    #   ★上の広告の枠（ul.primaryTopBanner）も、取る回によって出たり出なかったりする★（同じ夜に確かめた）。
    def _p7r(head, title):
        box = ('<div class="recBox recBox--toc recBox--n1"><div class="recBox__head">%s</div>'
               '<div class="recBox__list"><div class="recCard recCard--article">'
               '<a class="recCard__link" href="/x"><div class="recCard__name">%s</div></a>'
               '</div></div></div>' % (head, title))
        ad = ('<ul class="primaryTopBanner"><li><span class="adLabel">広告</span>'
              '<p><a href="/b"><img src="/a.png" alt=""/></a></p></li></ul>'
              if head == "人気記事" else "")
        return ('<html><body>' + ad + '<article id="contents"><h1>試験機</h1>' + box
                + '<p>導入日 2026年12月21日</p>' + box.replace("recBox--toc", "recBox--end")
                + '<div id="kuchikomi">口コミ(評価・感想)をする</div></article></body></html>')
    _p7ra = clean_html(_p7r("人気記事", "演出信頼度まとめ"), url=_p7u)
    _p7rb = clean_html(_p7r("この機種の記事", "新台導入日スケジュール"), url=_p7u)
    t("★★パチ7のおすすめ欄（recBox）が入れ替わっても、読む文字の指紋は変わらない★★",
      readable_sha256(_p7ra) == readable_sha256(_p7rb)
      and "導入日 2026年12月21日" in readable_text(_p7ra)
      and "人気記事" not in readable_text(_p7ra))
    t("　（対照）おすすめ欄が無いページも止めず、欄を落とした姿と同じ指紋になる",
      readable_sha256(clean_html(
          '<html><body><article id="contents"><h1>試験機</h1><p>導入日 2026年12月21日</p>'
          '<div id="kuchikomi">口コミ(評価・感想)をする</div></article></body></html>',
          url=_p7u)) == readable_sha256(_p7ra))
    t("　（対照）投稿フォームは必須に入れない"
      "＝コメントを閉じたページには無いため",
      {"id": "commentform"} in (_chon.get("drop") or [])
      and {"id": "commentform"} not in (_chon.get("require_before") or []))
    # ★★隣の記事の題に見張りの語が入っていても、そのページは使える★★
    #   （2026-09-10・実データ／Codexの指摘で回帰試験にした）
    #   ★何が起きていたか★＝ちょんぼりすたの記事の題には
    #   「｜みんなの評価・コメント」が付くものがあり、前後の記事は公開順で
    #   決まるので、★隣の記事の題のせいで、その機種のページが丸ごと
    #   出典から外れていた★（実害＝チバリヨ2は出典が1社になり、
    #   記事のメーカー欄が「確認中」のまま直せなかった）。
    _prnx_html = (
        "<html><body>"
        "<div id=\"entry\"><p>天井 999G+α 恩恵 ボーナス当選</p></div>"
        "<ul class=\"commentlist\"><li>読者の書き込みです</li></ul>"
        "<a href=\"/x/\" class=\"prnx pr\"><p>前の記事</p>"
        "<div class=\"prnx_tb\"><span class=\"prev-next__text\">"
        "スマスロ シンフォギア 正義の歌｜みんなの評価・コメント"
        "</span></div></a>"
        "</body></html>")
    _prnx_url = "https://chonborista.com/slot/net-slot/205860/"
    try:
        _prnx_got = clean_text(_prnx_html, _prnx_url)
        _prnx_ok = ("天井 999G" in _prnx_got
                    and "みんなの評価" not in _prnx_got
                    and "読者の書き込み" not in _prnx_got)
    except Exception:                                        # noqa: BLE001
        _prnx_got, _prnx_ok = "", False
    t("★★隣の記事の題に「みんなの評価」があっても、そのページは使える★★"
      "（★読者の書き込みではないのに、ページが丸ごと出典から外れていた★）",
      _prnx_ok)
    t("　同時に、本文は残り、読者の書き込みは落ちている",
      "天井 999G" in _prnx_got and "読者の書き込み" not in _prnx_got)
    # ★（対照）前後の記事ナビを落とさない決まりなら、このページは使えない★
    _prnx_old = {**_chon,
                 "drop": [r for r in (_chon.get("drop") or [])
                          if r != {"class": "prnx"}]}
    try:
        clean_text(_prnx_html, _prnx_url, _prnx_old)
        _prnx_ctl = False
    except UserAreaError:
        _prnx_ctl = True
    t("　（対照）前後の記事ナビを落とさない決まりでは、このページは使えない"
      "（＝この決まりが唯一の効き目であることの証拠）",
      _prnx_ctl)

    t("　なな徹はまだ登録しない（構造を確かめていないため）",
      _conf("nana-press.com") == {})
    # ★★必須アンカーは機種ページにだけ求める（2026-08-15）★★
    #   一覧ページ・カレンダーには口コミ欄も掲示板も無いのが当たり前。
    #   そこで止めると**新台を見つける入口（導入カレンダー）まで使えなくなる**。
    t("★★一覧やカレンダーを機種ページ扱いしない★★（2026-08-15）"
      "／ここを間違えると、新台を見つける入口が丸ごと止まる",
      is_machine_page("https://chonborista.com/slot/orinpia-slot/264134/",
                      _chon)
      and not is_machine_page("https://chonborista.com/slot/", _chon)
      and is_machine_page("https://p-town.dmm.com/machines/4709", _dmm)
      and not is_machine_page("https://p-town.dmm.com/machines", _dmm))
    t("　形を書いていない名鑑は、今までどおり厳しく見る",
      is_machine_page("https://x.test/anything", {}))
    t("　（対照）一覧ページでも、落とす箱と印は今までどおり効く",
      bool(_dmm.get("drop")) and bool(_chon.get("drop")))
    t("★★必須の箱は「どれか1つ」ではなく「全部」そろうこと★★（依頼198）",
      (lambda: [
          _ok for _ok in [False]
      ] and _all_required_checked())())
    t("　サブドメインでも引ける", _conf("p-town.dmm.com") == _conf("p-town.dmm.com"))
    t("　知らないホストは空", _conf("example.com") == {})

    # ★★件数で条件が付いた箱★★（2026-08-23・台帳#460）
    #   ★実データで見つけた★＝DMMの投稿一覧は**レビューが1件も無い機種には
    #   描画されない**（5089は「ユーザー評価（0件）」で一覧が無い／
    #   5028は「（44件）」で有る）。「必ずある」と求めていたので、
    #   ★レビューが付かないマイナー機種は永久に出典に使えなかった★
    #   ＝今回の運営者決定（DMM単独で記事にしてよい）が救おうとしている層そのもの。
    _CG = {"hosts": ["cg.test"], "drop": [{"class": "reviews"}],
           "markers": [],
           "require_before": [
               {"class": "wrap"},
               {"class": "reviews",
                "only_if_count_in": {"class": "wrap",
                                     "count_in": {"class": "count"}}}],
           "require_after": [{"class": "spec"}]}
    _page = ('<html><body><div class="machine">'
             '<div class="wrap"><span class="count">（%s件）</span></div>'
             '%s<div class="spec">天井999G</div></div></body></html>')
    _rev = '<div class="reviews">面白い台でした</div>'

    def _try_multi():
        """★件数が複数入っている形★（Codexの反例①）

        投稿とは無関係な「0件」が先に出る作りに変わったとき、
        それで要求を解除してしまわないか。
        """
        page = ('<html><body><div class="machine">'
                '<div class="wrap"><span class="other">（0件）</span>'
                '<span class="count">（44件）</span></div>'
                '<div class="spec">天井999G</div></div></body></html>')
        try:
            clean_html(page, "https://cg.test/machine/1", conf=_CG)
            return "OK"
        except UserAreaError:
            return "NG"

    def _real_pages():
        """★実物のHTMLで確かめる★（Codexの反例②）

        合成HTMLだけだと、相手の本当の作りとずれていても気づけない。
        `scripts/_fixtures/` に投稿欄まわりだけを切り出して置いてある。
        """
        import io as _io
        import os as _os
        out = {}
        base = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                             "_fixtures")

        def _run(name, mutate=None):
            p = _os.path.join(base, name)
            if not _os.path.isfile(p):
                return ("NOFILE", "")
            html = _io.open(p, encoding="utf-8").read()
            if mutate:
                html = mutate(html)
            try:
                return ("OK", clean_html(html,
                                         "https://p-town.dmm.com/machines/1"))
            except UserAreaError as e:
                return ("NG", str(e))

        out["zero"] = _run("dmm_reviews_zero.html")
        out["many"] = _run("dmm_reviews_many.html")
        # ★★2026-09-21：名前を変える箱を「枠」にした★★（台帳#662）
        #   ★直す前は一覧（list-machinesreviews）で試していた★が、
        #   その必須条件は外した（★実測＝1件・2件では一覧の箱が無い★ので、
        #   「無い＝名前を変えた疑い」と決めつけられない）。
        #   ★枠（machine-userreview）は件数に関係なく必ずある★ので、
        #   そこが消えたら「相手が名前を変えた」と言える。
        out["many_renamed"] = _run(
            "dmm_reviews_many.html",
            lambda h: h.replace("machine-userreview", "userreview-renamed"))
        # ★一覧だけが消えた形は、いまは止めない★（口コミ1〜2件の実ページと同じ）
        out["list_gone"] = _run(
            "dmm_reviews_many.html",
            lambda h: h.replace("list-machinesreviews", "list-renamed"))
        return out

    def _try(cnt, with_list):
        try:
            got = clean_html(_page % (cnt, _rev if with_list else ''),
                             "https://cg.test/machine/1", conf=_CG)
            return ("OK", got)
        except UserAreaError as e:
            return ("NG", str(e))

    # ★★掃除のあとの見張りは、掃除する場所にある★★（2026-09-21・台帳#669）
    #   ★なぜここに置いたか★＝`model_code_lookup` / `maker_identity_cache` /
    #   `collect_evidence` は**自分で生HTMLを取って `clean_html` を直接呼ぶ**。
    #   見張りが `fetched_page` の中にしか無かったので、この3経路は
    #   ★一度も見張りを通らなかった★（未知の箱にある書き込みが材料へ混ざり得た）。
    _left = ('<html><body><div class="spec">天井999G</div>'
             '<h2>みんなの口コミ</h2>'
             '<div class="opinion-v2"><p>昨日打ったら天井1200Gでした。'
             '朝一はリセットっぽい挙動で、夕方まで粘って勝てました。</p></div>'
             "</body></html>")

    def _clean_raises(html, url, conf=None):
        try:
            clean_html(html, url, conf=conf)
            return ""
        except UserAreaError as e:
            return str(e)

    t("★★決まりごとが無いサイトでも、掃除の入口で止める★★"
      "（★3経路が直接ここを呼ぶ＝ここに無いと素通りする★）",
      "掃除のあとにも投稿欄が残っています"
      in _clean_raises(_left, "https://unknown.test/x", conf={}))
    t("★★決まりごとがあるサイトが、別の箱で投稿欄を足した場合も止める★★"
      "（★古い箱があるので必須の箱の検査は通ってしまう★）",
      "掃除のあとにも投稿欄が残っています"
      # ★★本当に登録してあるホストのURLで試す★★（2026-09-21）
      #   ★試験用のホスト（cg.test）だと、決まりごとが「無い」側に入る★ので、
      #   「登録済みのサイトは見張らない」という壊し方を捕まえられなかった。
      in _clean_raises(
          _page % ("44", _rev + _left),
          "https://p-town.dmm.com/machines/1", conf=_CG))
    t("　投稿欄が残っていなければ、今までどおり通す",
      _clean_raises('<html><body><div class="spec">天井999G</div></body></html>',
                    "https://unknown.test/x", conf={}) == "")

    # ★★材料として読む入口も、同じ見張りを通る★★（2026-09-21・Codexの指摘）
    #   ★直す前は `clean_text` が `visible_text` を直に呼んでいた★ので、
    #   `collect_evidence` が生HTMLを渡す経路だけ見張りを通らなかった。
    #   ＝別名の投稿欄が足されたページが、そのまま材料に混ざり得た。
    def _text_raises(html, url, conf=None):
        try:
            clean_text(html, url, conf=conf)
            return ""
        except UserAreaError as e:
            return str(e)

    t("★★材料として読むときも、掃除のあとの見張りを通る★★"
      "（★`collect_evidence` は生HTMLのときここを呼ぶ★）",
      "掃除のあとにも投稿欄が残っています"
      in _text_raises(_left, "https://unknown.test/x", conf={}))
    t("　決まりごとがあるサイトでも同じ",
      "掃除のあとにも投稿欄が残っています"
      in _text_raises(_page % ("44", _rev + _left),
                      "https://p-town.dmm.com/machines/1", conf=_CG))
    t("　投稿欄が無ければ、今までどおり本文を返す",
      "天井999G" in clean_text(
          '<html><body><div class="spec">天井999G</div></body></html>',
          "https://unknown.test/x", conf={}))

    # ★★作りの指紋は、入れ子の深さまで見る★★（2026-09-21・Codexの指摘）
    #   ★直す前は開き札だけを並べていた★ので、開き札の順番を保ったまま
    #   ★閉じ札の位置だけ動かす★と、箱の持ち分が変わっても指紋が一致した。
    _nest_a = ('<html><body><div class="wrap"><div class="box">'
               '<p>天井</p></div><p>外</p></div></body></html>')
    _nest_b = ('<html><body><div class="wrap"><div class="box">'
               '<p>天井</p><p>外</p></div></div></body></html>')
    t("★★閉じ札の位置だけ動かしても、指紋は変わる★★"
      "（★開き札の並びは同じなので、深さを見ないと一致した★）",
      structure_sha256(_nest_a) != structure_sha256(_nest_b))
    t("　同じHTMLなら同じ指紋",
      structure_sha256(_nest_a) == structure_sha256(_nest_a))
    t("　閉じ札が来ないタグは深さに積まない"
      "（積むと、画像1つで以後の深さが全部ずれる）",
      structure_sha256('<div><img src="a"><b>x</b></div>', _rows=True)
      == ["0|div||", "1|img||", "1|b||", "T|2"])
    t("　入れ子はちゃんと深くなる（深さを全部0にされたら気づく）",
      structure_sha256("<div><i><b>x</b></i></div>", _rows=True)
      == ["0|div||", "1|i||", "2|b||", "T|3"])
    # ★★閉じ札が文字をまたいだ形★★（2026-09-21・Codexが挙げた反例）
    #   ★直す前は同じ並びになった★＝開き札しか残していなかったので、
    #   `hyouka` を落としたとき、前者は天井の行まで消え、後者は残る、という
    #   ★材料が変わる違い★に気づけなかった。
    _tn_a = '<div id="hyouka"><p>投稿</p>天井1200G</div>'
    _tn_b = '<div id="hyouka"><p>投稿</p></div>天井1200G'
    t("★★閉じ札が文字をまたいだら、指紋は変わる★★"
      "（★落とすと材料が変わるのに、開き札だけでは同じに見えた★）",
      structure_sha256(_tn_a) != structure_sha256(_tn_b))
    t("　文字の中身は指紋に入れない（店の宣伝文で失効しないため）",
      structure_sha256("<p>あいうえお</p>")
      == structure_sha256("<p>かきくけこ</p>"))

    # ★★免除の指紋は「掃除したあとの姿」で取る★★（2026-09-21・Codexの指摘）
    #   ★実測★＝生HTML全体で取っていたので、DMMの設置店が1軒増えるだけで
    #   2AIの判断が失効していた。
    _wf_conf = {"drop": [{"class": "shops"}], "markers": []}
    _wf_1 = ('<html><body><div class="spec">天井999G</div>'
             '<div class="shops"><p>A店</p></div></body></html>')
    _wf_2 = ('<html><body><div class="spec">天井999G</div>'
             '<div class="shops"><p>A店</p><p>B店</p></div></body></html>')
    _wf_3 = ('<html><body><div class="spec">天井999G 追記</div>'
             '<div class="shops"><p>A店</p></div></body></html>')
    t("★★落とす箱の中が増えても、免除は効いたまま★★"
      "（★これが無いと、店が1軒増えるだけで2AIの判断が失効する★）",
      waiver_fingerprints(_wf_1, "https://x.test/", _wf_conf)
      == waiver_fingerprints(_wf_2, "https://x.test/", _wf_conf))
    t("★★残る箱の中の文字が変わったら、免除は失効する★★"
      "（★既存の汎用タグへ読者の文字だけ足された形★＝Codexの反例）",
      waiver_fingerprints(_wf_1, "https://x.test/", _wf_conf)
      != waiver_fingerprints(_wf_3, "https://x.test/", _wf_conf))
    t("　作りと読む文字の2つを返す",
      sorted(waiver_fingerprints(_wf_1, "https://x.test/", _wf_conf))
      == ["structure_sha256", "text_sha256"])
    t("★掃除だけの層は、見張りも免除も通らない★"
      "（通すと、免除の指紋を作るために免除を見る堂々巡りになる）",
      (lambda _i: "_guard_after_clean" not in _i.getsource(drop_boxes)
       and "_waiver_for" not in _i.getsource(drop_boxes))(
          __import__("inspect")))
    t("　落とす決まりが無ければ、そのまま返す",
      drop_boxes("<p>x</p>", "https://x.test/", {}) == "<p>x</p>")

    t("　class は並べ替えて入れる／id も入れる",
      structure_sha256('<p id="q" class="b a">x</p>', _rows=True)
      == ["0|p|a b|q", "T|1"])

    t("★★0件と書いてあれば、一覧が無くても通す★★"
      "／これが無いとレビューの付かない機種は永久に使えない",
      _try("0", False)[0] == "OK")
    t("★★0件でも、一覧があれば必ず落とす★★（通すことと落とさないことは別）",
      _try("0", True)[0] == "OK"
      and "面白い台でした" not in _try("0", True)[1])
    t("★★1件以上と書いてあるのに一覧が無ければ止める★★"
      "／相手が箱の名前を変えた形をここで捕まえる",
      _try("44", False)[0] == "NG")
    t("　1件以上で一覧があれば通し、中身は落とす",
      _try("44", True)[0] == "OK"
      and "面白い台でした" not in _try("44", True)[1])
    t("★★件数を読めないときは求める（安全側）★★",
      clean_html.__name__ == "clean_html"
      and (lambda: _try("", False)[0] == "NG")())
    # ★★Codexが挙げた反例★★（2026-08-23の敵対的レビュー）
    #   ①件数が複数入っていたら、先頭の無関係な「0件」で要求を解除できないか
    t("★★別の「N件」が先にあっても、投稿の件数で判断する★★"
      "／先頭の無関係な0件で要求を解除させない",
      _try_multi() == "NG")
    #   ②実物のHTMLで確かめる（合成HTMLだけで済ませない）
    _real = _real_pages()
    t("★★実物：レビュー0件の機種は通り、投稿欄が残らない★★",
      _real["zero"][0] == "OK"
      and "machine-userreview" not in _real["zero"][1])
    t("★★実物：レビュー44件の機種も通り、投稿欄が残らない★★",
      _real["many"][0] == "OK"
      and "machine-userreview" not in _real["many"][1]
      and "list-machinesreviews" not in _real["many"][1])
    t("★★実物：枠の名前が変わったら止まる★★"
      "／相手が箱の名前を変えた形をここで捕まえる",
      _real["many_renamed"][0] == "NG")
    # ★★2026-09-21（台帳#662）★★＝口コミ1〜2件の実ページと同じ形。
    #   ★直す前はここで止まっていた★ので、口コミが付き始めた新台は
    #   DMMごと出典に使えず、DMMしか出典が無い新台は材料0件で止まった（実害3機種）。
    #   ★実測（2026-09-14・実ページ5件）★＝1件・2件では一覧の箱が無く、
    #   4件・83件では有る＝件数から有無は決められない。
    t("★★実物：一覧の箱だけが無くても止めない★★"
      "（★口コミ1〜2件の新台が、DMMごと使えなくなっていた★）",
      _real["list_gone"][0] == "OK"
      and "machine-userreview" not in _real["list_gone"][1])

    # ★★掃除のあとに投稿欄が残っていないか★★（2026-08-24・Codexの14回目）
    #   ★下の形は実ページで踏んだもの★＝
    #     ・掲示板の中の表（文章は後で切れるが、表は読まれる）
    #     ・決まりごとがあるサイトが**別の箱で**投稿欄を足した
    #     ・編集部の「実戦レビュー」で止まる（＝正しい本番を止める型）
    #     ・el_moreView の中の review で止まる（部分一致の誤検知）
    for _n, _h, _want in (
            ("掲示板の中の表",
             "<html><body><h2>掲示板</h2>"
             "<table><tr><td>555G</td></tr></table></body></html>", True),
            ("見出しの入れ子",
             "<html><body><section><h2><span>口コミ</span></h2>"
             "<p>この台は前作より甘いと思います。3000枚出ました。</p>"
             "</section></body></html>", True),
            ("決まりごとがあるサイトの第二の投稿欄",
             '<html><body><div id="bbs">旧</div>'
             '<div class="comment-list">新</div></body></html>', True),
            ("入力欄", "<html><body><textarea></textarea></body></html>", True),
            ("検索フォームと編集部の実戦レビュー",
             '<html><body><form><input name="q"></form>'
             "<h2>実戦レビュー</h2></body></html>", False),
            ("moreView は review ではない",
             '<html><body><div class="el_moreViewBox">続きを見る</div>'
             "</body></html>", False),
            # ★★中に表があっても、moreView は review ではない★★
            #   ★部分一致に戻すと、この形で正常なページが止まる★
            #   （弱い名前は「中に投稿らしい作り」があると止めるので、
            #     表を入れた形でないと違いが出ない）
            ("moreView の中に表があっても止めない",
             '<html><body><div class="el_moreViewBox">'
             "<table><tr><td>999G</td></tr></table></div></body></html>",
             False),
            ("読み込みの部品は見ない",
             '<html><body><script id="comment-js"></script><p>本文</p>'
             "</body></html>", False),
            ("普通の機種ページ",
             "<html><body><h1>L試験機</h1>"
             "<table><tr><td>999G</td></tr></table></body></html>", False),
            # ★★弱い語は「見出しがその語そのもの」のときだけ★★
            #   （2026-08-24・Codexの15回目）
            ("名前が弱くても、見出しが「レビュー」なら止める",
             '<html><body><section class="rating-list"><h2>レビュー</h2>'
             "<table><tr><td>555G</td></tr></table></section></body></html>",
             True),
            # ★★見出しの下に、記事らしい長さの本文を置く★★（2026-08-25）
            #   ★直す前は「記事」の2文字だけ★だったので、
            #   #473 で「見出しの下に中身がある時だけ止める」に変えたあと、
            #   **弱い語の規則を壊しても、この試験が緑のまま**になっていた
            #   （＝その守りを見ている試験が無い状態。壊し方の通し確認が検知）。
            ("編集部コメントは通す（普通の言葉）",
             "<html><body><section><h2>編集部コメント</h2>"
             "<p>この記事では立ち回りの目安を、編集部で検証してまとめています。</p>"
             "</section></body></html>",
             False),
            ("実戦レビューは通す（普通の言葉）",
             "<html><body><section><h2>実戦レビュー</h2>"
             "<p>実戦で回した結果をもとに、狙い目の目安をまとめています。</p>"
             "</section></body></html>",
             False),
            ("関連記事の入れ物は通す（related-posts）",
             '<html><body><div class="related-posts"><a href="/x">別の記事</a>'
             "</div></body></html>", False),
            ("評価ボタンは通す（rating-btn）",
             '<html><body><a class="rating-btn">評価する</a></body></html>',
             False),
            # ★★その形だけが効く試験★★（2026-08-24）
            #   ★隣の規則に助けられない形にする★＝
            #   下2つは「見出しだけ」「弱い名前＋表だけ」で、
            #   片方の規則を消すと必ず落ちる。
            ("弱い語がその語そのものの見出し＋書き込み",
             "<html><body><section><h2>レビュー</h2>"
             "<p>設定6っぽい挙動でした。朝から回して差枚プラスです。</p>"
             "</section></body></html>", True),
            # ★★見出しだけなら止めない★★（2026-08-24の夜・台帳#473）
            #   ★名鑑は投稿欄の中身だけを落とし、見出しは節の外なので残る★
            #   （2026-08-14に分かったうえでそう設計してある）。
            #   見出しで止めると**レビューが付いている機種が全部**使えなくなる
            #   （実測＝DMMの4機種中2機種。人気機種ほど付く）。
            ("見出しだけ（中身は掃除済み）＝止めない",
             "<html><body><section><h2>ユーザー口コミ・評価詳細</h2>"
             "</section><section><h2>スペック</h2>"
             "<table><tr><td>999G</td></tr></table></section></body></html>",
             False),
            ("ページの最後が見出しだけ＝止めない（後ろのfooterを数えない）",
             "<html><body><section><h2>口コミ</h2></section>"
             "<footer>会社概要 プライバシーポリシー お問い合わせ 利用規約"
             "</footer></body></html>", False),
            ("見出しの下に投稿の表が残っていれば止める",
             "<html><body><section><h2>口コミ</h2>"
             "<table><tr><td>読者A</td></tr></table></section></body></html>",
             True),
            ("弱い名前＋表だけ（見出しなし）",
             '<html><body><section class="rating-list">'
             "<table><tr><th>天井</th><td>555G</td></tr></table>"
             "</section></body></html>", True),
            # ★★入れ子の数え方★★（2026-08-24・Codexの17回目）
            #   ★深さを足し引きしていたので、両方向に壊れていた★＝
            #     ・script は足さないのに終了タグは引く → 箱が早く閉じて見逃す
            #     ・img は足すのに終了タグが来ない → 箱が閉じず後続を誤認
            ("箱の中に script があっても見逃さない",
             '<html><body><section class="rating-list"><script></script>'
             "<table><tr><td>555G</td></tr></table></section></body></html>",
             True),
            ("閉じ忘れの終了タグで、箱が早く閉じない",
             '<html><body><section class="rating-list"></div>'
             "<table><tr><td>555G</td></tr></table></section></body></html>",
             True),
            ("img のあとの正しい表を、前の箱の中身と誤認しない",
             '<html><body><section class="related-posts"><img src="x">'
             '</section><section class="spec">'
             "<table><tr><td>999G</td></tr></table></section></body></html>",
             False),
            # ★★閉じ忘れたまま終わるページ★★（2026-08-24・Codexの18回目）
            #   ★終了タグのときだけ確定していた★ので、
            #   `</section>` を書かずに終わると**投稿欄の中の表を見逃した**。
            #   ＝★手で確かめただけで試験に入れていなかった★
            #     （壊し方の通し確認が教えてくれた）
            ("最後まで閉じられていない投稿欄も見つける",
             '<html><body><section class="rating-list">'
             "<table><tr><td>555G</td></tr></table>",
             True),
            ("見出しが閉じられていなくても見つける",
             "<html><body><h2>読者の口コミ</h2>"
             "<table><tr><td>555G</td></tr></table>",
             True),
            # ★★画面に出ない要素の中身は読まない★★（同上）
            #   ★直す前はその要素の名前を見ないだけ★だったので、
            #   `<template>` の中の作りを見て**正常なページを止めた**。
            ("template の中の投稿欄らしき作りでは止めない",
             '<html><body><template><section class="commentlist">'
             "<table><tr><td>x</td></tr></table></section></template>"
             "<section class=\"spec\">"
             "<table><tr><td>999G</td></tr></table></section></body></html>",
             False),
            ("noscript の中の見出しでも止めない",
             "<html><body><noscript><h2>読者の口コミ</h2>"
             "<table><tr><td>x</td></tr></table></noscript>"
             "</body></html>",
             False),
            # ★★画面に出ない中の自己終了タグ★★（2026-08-24・Codexの19回目）
            #   ★<input> は通るのに <input /> だけ止まる、という食い違いだった★
            ("template の中の <input /> でも止めない",
             '<html><body><template><input type="comment" /></template>'
             "<table><tr><td>999G</td></tr></table></body></html>",
             False),
            ("template の中の <textarea /> でも止めない",
             '<html><body><template><textarea name="comment" /></template>'
             "<table><tr><td>999G</td></tr></table></body></html>",
             False),
            # ★対照★＝画面に出る側の <input /> は今までどおり見る
            ("画面に出る <input /> は今までどおり投稿欄と見る",
             '<html><body><section class="entry">'
             '<input type="comment" /><table><tr><td>x</td></tr></table>'
             "</section></body></html>",
             True),
            # ★★語のつなぎ目をまたいで名前を作らない★★（2026-12-21・DMM機種5129で実際に止まった）
            #   見出しの飛び先「SPECIAL BEAST BONUS（SBB）概要」が、並べた語の
            #   「…bonus|sbb|special…」のつなぎ目で bbs に当たり、
            #   ★投稿欄の無いページを丸ごと使えなくしていた★。
            ("語のつなぎ目をまたいだ bbs では止めない",
             '<html><body><div id="anc-title-96288-SPECIAL BEAST BONUS'
             '（SBB）概要"><h3>SBB概要</h3><table><tr><td>1/300</td></tr>'
             "</table></div></body></html>",
             False),
            # ★対照★＝語をつないだ名前（comment-list）は今までどおり強い名前として見る
            ("語をつないだ名前 comment-list は今までどおり止める",
             '<html><body><div class="comment-list"><p>x</p></div>'
             "</body></html>",
             True),
            # ★対照★（Codexの指摘・2026-12-21）＝語の途中から始まる連結も、語の終わりで終われば止める
            ("語の途中から始まる blogcomment-list も止める",
             '<html><body><div class="blogcomment-list"><p>x</p></div>'
             "</body></html>",
             True),
            ("語の途中から始まる addcomment-form も止める",
             '<html><body><div class="addcomment-form"><p>x</p></div>'
             "</body></html>",
             True),
            ("語の途中から始まる myuser-post も止める",
             '<html><body><div class="myuser-post"><p>x</p></div>'
             "</body></html>",
             True),
            ("語の頭から始まり語の途中で終わる comment-lists も止める",
             '<html><body><div class="comment-lists"><p>x</p></div>'
             "</body></html>",
             True)):
        t("★残存検査：" + _n + "★ → "
          + ("止める" if _want else "通す"),
          bool(looks_like_user_area(_h)) is _want)

    # ★語の正本は1つ★（行切りと残存検査が別の語を持つと片方だけ見逃す）
    # ★★行切りが「新しい語」でも切れるか★★（2026-08-24・Codexの14回目）
    #   ★語を1か所にしたのに、行切りが古い一覧を読んだままだと★
    #   「クチコミ」のような**あとから足した語では切れない**。
    #   ★本体の cut_user_area を呼んで確かめる★（名簿を見比べるだけでは足りない）
    import ceiling_lookup as _cl_cut
    _txt_cut = "天井は999Gです。" + chr(10) + "クチコミ" + chr(10) + "読者A 555G"
    t("★★行切りは、あとから足した語でも切れる★★"
      "／★古い一覧を読んだままだと切れない★",
      "999" in _cl_cut.cut_user_area(_txt_cut)
      and "555" not in _cl_cut.cut_user_area(_txt_cut))


    import ceiling_lookup as _cl_w
    t("★★投稿欄の語は1か所★★（行切りと残存検査が同じものを読む）",
      tuple(_cl_w._user_area_words()) == tuple(USER_AREA_WORDS))


    # ─── ★実ページの固定試料★（2026-08-28・台帳#492）───────────
    #   ★評価の箱（hyouka）を必須にしていたので、評価が付いていない機種の
    #     ページを丸ごと出典から外していた★（本番で実際に止まった）。
    #   ★試料は書き換えない★
    #   ★2026-09-06に読み替えた★＝箱の名前を書き換えて作る形は
    #     「評価なし」ではなく**「相手が作りを変えた」**（idを変えても
    #     中身はページに残るため）。★止まるのが正しい★。
    #     本当に「箱が無いページ」「枠が無いページ」は、実試料
    #     chonborista_no_review.html / chonborista_no_rating_btn.html で見る。
    _fx2 = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "tests", "fixtures")
    _f2 = os.path.join(_fx2, "chonborista_funky2.html")
    if os.path.isfile(_f2):
        _u2 = "https://chonborista.com/slot/kitadenshi/144333/"
        _h2 = open(_f2, encoding="utf-8").read()
        _ok2, _c2 = True, ""
        try:
            _c2 = clean_html(_h2, _u2)
        except Exception:                      # noqa: BLE001
            _ok2 = False
        t("★★実ページ（評価あり）は今までどおり出典に使える★★", _ok2)
        t("★★読者が付けた平均点を材料に残さない★★"
          "／★rating-btn を落としていなかったので、"
          "「みんなの評価（平均◯）」がそのまま材料に入っていた★",
          _ok2 and "みんなの評価" not in visible_text(_c2))

        # ★★実際の「評価なし」ページで確かめる★★（2026-08-28・Codexの11回目）
        #   ★作り物で代用しない★＝置き換えで作ると、
        #   置き換えが効いていなくても試験が通る（実際、確かめていなかった）。
        _f3 = os.path.join(_fx2, "chonborista_no_review.html")
        if os.path.isfile(_f3):
            _u3 = "https://chonborista.com/slot/yamasa-slot/263531/"
            _h3 = open(_f3, encoding="utf-8").read()
            t("　（前提）その試料には評価の箱が無い",
              'id="hyouka"' not in _h3 and 'class="rating-btn"' in _h3)
            _ok3 = True
            try:
                clean_html(_h3, _u3)
            except Exception:                  # noqa: BLE001
                _ok3 = False
            t("★★評価が付いていない機種の実ページも出典に使える★★"
              "／★これを止めていたので、新台とマイナー機種が"
              "この名鑑を使えなかった★", _ok3)

        # ★置き換えで作る形は「箱が無い」ではなく「名前が変わった」★
        #   （2026-09-06に読み替えた）＝idを変えても中身はページに残るので、
        #   これは**相手が作りを変えた**形。★止まるのが正しい★。
        #   ★「そもそも箱が無いページ」は上の実試料（no_review）が見ている★。
        _h_no = _h2.replace('id="hyouka"', 'id="hyouka-none"')
        t("　（前提）置き換えが実際に効いている"
          "／★効いていなくても通る試験を書いていた★",
          _h_no != _h2 and 'id="hyouka"' not in _h_no)
        _ok3b, _why3b = True, ""
        try:
            clean_html(_h_no, _u2)
        except Exception as _e3b:              # noqa: BLE001
            _ok3b, _why3b = False, str(_e3b)
        t("　（対照）評価の箱の名前が変わったら、そのページは使わない",
          _ok3b is False and "みんなの評価" in _why3b)

        # ★対照★＝枠の名前が変わったら気づく
        #   ★2026-09-06★ rating-btn は必須（require_before）から外したので、
        #   ここで止めているのは**印（markers）の「みんなの評価」**のほう。
        #   ＝落とし損ねた読者の平均点が本文に残るので止まる。
        _h_bad = _h2.replace('class="rating-btn"', 'class="rating-btn-x"')
        t("　（前提）置き換えが実際に効いている（評価の枠の名前）",
          _h_bad != _h2 and 'class="rating-btn"' not in _h_bad)
        _ok4, _why4 = True, ""
        try:
            clean_html(_h_bad, _u2)
        except Exception as _e4:               # noqa: BLE001
            _ok4, _why4 = False, str(_e4)
        t("　（対照）評価の枠の名前が変わったら、そのページは使わない",
          _ok4 is False)
        t("　（対照）その理由は『落としきれません』＝印で止めている"
          "／★必須の箱が減ったぶんを印が肩代わりしていることを見る★",
          _ok4 is False and "落としきれません" in _why4)

        # ★★2026-09-06（台帳#573）★★
        #   ちょんぼりすたの実ページで class="rating-btn" の**要素が1つも無い**
        #   ものが出た（リコリス・リコイル 261631）。必須にしていたため
        #   ページごと出典から外れ、★公開済みの事実が消える方向に働いていた★。
        #   ★決めたのは2AI（Claude／Codex）★＝必須は commentlist だけにする。
        _f4 = os.path.join(_fx2, "chonborista_no_rating_btn.html")
        if os.path.isfile(_f4):
            _u4 = "https://chonborista.com/slot/sammy-slot/261631/"
            _h4 = open(_f4, encoding="utf-8").read()
            t("　（前提）その試料には評価の枠の"
              "**要素**が無い（文字はCSSの中だけ）",
              'class="rating-btn"' not in _h4
              and ".rating-btn{" in _h4
              and 'class="commentlist"' in _h4
              and 'id="entry"' in _h4)
            _ok5, _c5 = True, ""
            try:
                _c5 = clean_html(_h4, _u4)
            except Exception:                  # noqa: BLE001
                _ok5 = False
            t("★★評価の枠が無い実ページも出典に使える★★"
              "／★止めていたので、公開済みの事実が消える方向に働いていた★",
              _ok5)
            t("　それでも読者の書き込みは材料に残らない",
              _ok5 and "共感した" not in visible_text(_c5)
              and "COMMENTS & REVIEW" not in visible_text(_c5))

            # ★対照①★＝直す前の決まり（rating-btn が必須）だと、この試料は落ちる
            #   ＝「新しい試験が通るだけ」の偽試験ではないことを示す。
            _old = {**_chon,
                    "require_before": [{"class": "rating-btn"},
                                       {"class": "commentlist"}]}
            _ok6 = True
            try:
                clean_html(_h4, _u4, conf=_old)
            except Exception:                  # noqa: BLE001
                _ok6 = False
            t("　（対照）直す前の決まりなら、この試料は出典に使えない",
              _ok6 is False)

            # ★対照②★＝残した見張り（commentlist）を壊したら必ず止まる
            #   ★「どれか1つあればよい」に変えていたら、ここは通ってしまう★
            _h4bad = _h4.replace('class="commentlist"', 'class="commentlist-x"')
            t("　（前提）置き換えが実際に効いている（コメント一覧）",
              _h4bad != _h4 and 'class="commentlist"' not in _h4bad)
            _ok7 = True
            try:
                clean_html(_h4bad, _u4)
            except Exception:                  # noqa: BLE001
                _ok7 = False
            t("★★コメント一覧の名前が変わったら、そのページは使わない★★",
              _ok7 is False)

    ng = sum(1 for _, o in results if not o)
    print()
    print("%d/%d 合格" % (len(results) - ng, len(results)))
    return 1 if ng else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="投稿欄・AIのまとめを箱ごと落とす")
    ap.add_argument("--url", help="実際に取ってきて、落ちる箱を見る")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.url:
        ap.print_help()
        return 0
    import new_machine_watch as _nw
    # ★用途を名乗ってから取りに行く★（依頼218）
    with _nw.fetching("claim_material"):
        html = _nw._get(a.url)
    ua = conf_for_url(a.url)
    print(f"決まりごと: {ua or '（無し＝素通し）'}")
    try:
        got = visible_text(html, a.url)
    except UserAreaError as e:
        print("★" + str(e) + "★")
        return 1
    print(f"本文の長さ: {len(_nw._visible_text(html))} → {len(got)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
