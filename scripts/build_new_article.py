"""build_new_article.py — 集めた材料から新台の記事データを組み立てる。

★書くのは「裏取りできた材料」だけ★
  文章を作文しない。集まらなかった項目は**書かない**（埋めない・推測しない）。
  字数を満たすための加筆はしない（1500字ルールは廃止済み）。

★出せるのは preview（先行記事）まで★
  この段階で作るのは `status: "preview"` の最小記事。
  noindex になり、検索には出ない。complete への昇格は、
  裏取りが揃って `claim_pipeline` が READY を返してから。

★書き込む前に必ず確かめること（呼び出し側の責任）★
  - `task_guard.py claim` で今日の担当機種であること
  - `task_lock.py check` でロックを持っていること
  - 既にある機種を上書きしないこと（このスクリプトも二重に確かめる）

使い方:
    python scripts/build_new_article.py --slug binmusume --name "Lすーぱぁびん娘" \\
        --maker bellco --official-url https://www.s-bellco.co.jp/products/slot/lbinko/ \\
        --release 2026-08 --material material.json          # 既定 dry-run
    python scripts/build_new_article.py ... --apply
    python scripts/build_new_article.py --selftest
"""

from __future__ import annotations

import argparse
import html as _html
import json
import os
import re
import sys
import unicodedata
from datetime import date

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "scripts"))

import page_decision as _pd           # noqa: E402
import safe_json as _sj               # noqa: E402
import spec_lookup as _sl             # noqa: E402

MACHINES = os.path.join(BASE, "assets", "data", "machines.json")
DETAILS = os.path.join(BASE, "assets", "data", "machine-details")

# slug に使ってよい形（★推測で作らない・URLの末尾から取る★）
_SLUG_OK = re.compile(r"^[a-z][a-z0-9_]{1,40}$")

# 固定文。★ここに数値を書かない★
# ★時間で嘘になる語（導入予定・登場予定・導入前）を書かない★
#   （2026-08-04・Codex70〜72回目。導入日を過ぎた瞬間に記事が古くなり、
#     8/3導入の7機種で実際に「導入予定」のまま公開が続いた。
#     いつ読んでも真になる文言だけを使う）
# ★確認した日付を読者向けに出さない★（2026-08-04・運営者判断）
#   日付は情報を新しくせず「古さの申告」にしかならない。時間が経つと
#   放置サイトに見え、更新のたびに日付だけ動けば別の不誠実になる。
#   鮮度は表示ではなく**再確認の仕組み**（台帳#220）で担保する。
#   ★代わりに「時間に言及しない書き方」にする★＝いつ読んでも真になる文。
#   （Codexの指摘は「読者の現在に依存する表現が時間で嘘になる」ことなので、
#     相対表現も日付も使わなければ、その懸念自体が消える）
# ★ページ全体への断り書きは書かない★（2026-08-04・運営者判断）
#   「確認が取れた項目のみ掲載」を毎ページ繰り返しても読者の役に立たない。
#   代わりに**未確認の項目の場所に「未確認」と書く**（下の PENDING_TEXT）。
# ★★書き出しも「です・ます」にそろえる★★（2026-09-02・運営者の判断「Aで。」）
#   ★直す前は後半が体言止め★（「…2026年10月5日 導入。」）で、
#   ★機械が作った時点で文体の決まりから外れていた★。
#   そのため育成で導入日が月→日に細かくなるたび、
#   文体の見張り（監査55）が「新しい違反」と見て書き込みを取り消し、
#   ★その機種の育成が必ず失敗していた★（台帳#552）。
LEAD_TEMPLATE = "{name}の機種情報ページです。登場時期は{release}です。"
LEAD_NO_DATE = "{name}のページです。登場時期は当サイトでは確認できていません。"
# ★生成物に混ぜてはいけない語★（検査でも使う）
STALE_WORDS = ("導入予定", "登場予定", "導入前")


# ★未確認の項目は「箱」を先に作り、そこに未確認と書く★（2026-08-04・運営者判断）
#   ページ全体への断り書きを繰り返すのではなく、**その項目の場所**に書く。
#   読者は何が分かっていて何が分かっていないかを一目で把握でき、
#   確認が取れたらこの1文を中身に差し替えるだけで済む。
# ★運営者が選んだ文言（2026-08-12）★／「解析待ち」は導入後に嘘になるので使わない
#   （当サイトが確認していない、はいつ見ても正しい）
# ★★根拠の名乗り（2026-08-23・運営者決定＋Codexの設計）★★
#   ★なぜ値ごとに書くのか★＝表ごとに「出典2件で確認」と一括で名乗ると、
#   DMM単独確認が1件でも混ざった瞬間に**表全体の名乗りが嘘**になる。
#   これは台帳#443（sf6・確かめていない「2件で一致」の名乗り）とまったく同じ型で、
#   ★誤情報より悪い「根拠の詐称」★になる。
#   ★表示文から根拠を逆算しない★＝根拠区分（basis）から表示文を作る。
BASIS_SUFFIX = {
    # 独立2出典は今までどおり何も書かない（それが当サイトの既定だから）
    "INDEPENDENT_MULTI": "",
    # ★★サイト名を出さない★★（2026-08-26・運営者の指示）
    #   ★弱さは伝えるが、どこから採ったかは書かない★
    # ★★読者向けの名乗りは付けない★★（2026-10-14・運営者の判断「印を消して数値だけ出す」）
    #   ＞ 確認1件って何？ 他サイトを確認してるっていちいち前面に出したくない
    #   ★「確認1件」と書けば、どこかで確認している＝よそを見ていると読める★。
    #   ★根拠の区分は内部に残す★＝検索の濃さに数えない（page_decision）・
    #   根拠の分からない値は公開を断る（_basis_tag）のは今までどおり。読者に出す文字だけ空にする。
    "SINGLE_NEAR_RELEASE": "",
}
# ★単独確認が混ざったときの断り書き★＝同じ理由で出さない（2026-10-14・運営者の判断）
SINGLE_SOURCE_NOTE = ""


def _basis_tag(basis) -> str:
    """★値のうしろに付ける根拠の名乗り★

    ★★知らない区分は公開しない★★（2026-08-24・Codexの3回目の指摘1）
      ★直す前は空文字を返していた★。すると、

        ①抽出器が根拠を保存し忘れる
        ②検索の濃さには数えない（白名簿なので、ここは安全側に働く）
        ③★けれど記事には**断りなしの普通の値**として出る★

      という経路が通った。★検索に載せなくても読者はページを見られる★ので、
      「DMMだけで確認した値」が2出典で確かめた値と同じ顔で並ぶ。
      ＝当サイトが根拠を偽ったことになる（台帳#443と同じ型）。

      → ★空で流さず、公開そのものを断る★。
    """
    t = str(basis or "")
    if t not in BASIS_SUFFIX:
        raise BuildError(
            f"採用した値に根拠がありません（区分: {basis!r}）／"
            "★根拠の分からない値は記事にしません★"
            "／抽出器が basis を保存し忘れていないか確かめてください")
    return BASIS_SUFFIX[t]


# ★根拠を持たせる場所★＝★名簿そのものを読む★（2026-08-24・Codexの5回目）
#   ★手書きの表をやめた★＝以前は同じ内容を2か所に書いており、
#   「名簿を1か所にした」と報告しながら**関所は手書きの表を読んでいた**。
#   ここで組み立てれば、名簿に足した箱は必ず関所を通る。
_BASIS_REQUIRED = tuple(_pd.READER_BOXES.items())


def require_basis(material: dict, slug: str = "") -> None:
    """★採用した値すべてに、分かる根拠が付いているか★（公開の境界で見る）

    ★名乗りを出す場所だけを見ても足りない★（2026-08-24）
      表示のたびに `_basis_tag` を通せば大半は捕まるが、
      **表示の仕方を1つ足したときに通し忘れる**（今日それを4回やった）。
      材料の側で一度だけ全部を見ておけば、
      表示の書き方が変わっても抜けない。

    ★CZの G数・期待度は、値があるときだけ根拠を求める★
      （値が無いのに根拠だけ要求すると、正しい材料を弾いてしまう）
    """
    recs = _2ai_records(slug) if slug else {}
    for box, keys in _BASIS_REQUIRED:
        got = (material or {}).get(box) or {}
        rows = got.get("adopted") if isinstance(got, dict) else None
        if rows is None and isinstance(got, dict):
            items = list(got.items())           # adopted直下が辞書の形
        else:
            items = [("", x) for x in (rows or [])]
        for name, c in items:
            if not isinstance(c, dict):
                continue
            # ★読者に出さない値には名乗りを求めない★（2026-08-24）
            #   型式名は記事に書かない決まりで、監査47が消している。
            #   ★名簿は判定書と同じものを読む★＝同じ規則を2か所に書かない。
            if name in getattr(_pd, "RETIRED_CLAIMS", ()):
                continue
            if _confirmed_by_2ai(c, slug, recs):
                continue                 # ★2AIの確定値は別の道で根拠が残る★
            # ★★2AIの印がある行は、控えの照合だけが証明★★（2026-08-29）
            #   ★2026-08-29に確定値へも basis を刻むようにした★ので、
            #   ここで下の検査へ落とすと、★控えから消えた値でも
            #   根拠の印だけで通ってしまう★（実際に弱めてしまい、
            #   対照実験の3件が落ちて気づいた）。
            #   ＝印を名乗るなら、控えに実在することを求める。
            if slug and c.get("_from") == "confirmed_values":
                raise BuildError(
                    f"2AIの確定値と名乗っていますが、控えに実在しません"
                    f"（{c.get('_field') or name or box}）")
            for k in keys:
                # ★G数・期待度は、値があるときだけ根拠を求める★
                #   （値が無いのに根拠だけ要求すると正しい材料まで弾く）
                if k != "basis" and c.get(k.replace("_basis", "")) in (
                        None, "", []):
                    continue
                _basis_tag(c.get(k))


def _2ai_records(slug: str) -> dict:
    """その機種について、控えに実在する2AIの確定値を読む（項目名→記録）。

    ★読めなければ「1件も無い」とする★＝印だけの行は通らなくなる。
    （fail-closed。控えが壊れた日に、根拠の無い値を公開しない）
    ★項目名のまま返す★（2026-08-24・Codexの5回目＝値だけで照合すると、
      別項目の控えを証明に使えてしまう）。
    """
    try:
        import confirmed_values as _cv
        return dict(_cv.for_slug(slug) or {})
    except Exception:                                        # noqa: BLE001
        return {}


def _core(d):
    """出所や出典URLを除いた「値そのもの」（控えとの照合に使う）。

    ★★basis も除く★★（2026-08-29）
      2AIの確定値にも根拠を刻むようにしたので（＝検索の濃さに数えるため）、
      除かないと★正しい確定値が控えと一致しなくなる★。
      basis は「どんな根拠で採ったか」であって値の一部ではない。
      ★除いても関所は緩まない★＝
      控えに実在するかの照合（_confirmed_by_2ai）はそのまま働き、
      根拠の有無を見る検査（require_basis）は basis を別に見ている。
    """
    if not isinstance(d, dict):
        return d
    return {k: v for k, v in d.items()
            if not str(k).startswith("_")
            and k not in ("sources", "basis")}


def _confirmed_by_2ai(row, slug: str = "", records=None) -> bool:
    """★2AIが確定させた値か★（★自己申告では通さない★）

    ★★2026-08-24・Codexの4回目の指摘★★
      ★直す前は文字列を1つ見るだけだった★＝

          row.get("_from") == "confirmed_values"

      これは**材料の中の文字列**なので、誰でも付けられる。
      ＝任意のスペック行に印を付ければ、根拠の関所を素通りして
      公開まで到達できた（＝関所を自分で開ける鍵を配っていた）。

    ★直した後★＝印に加えて、**その機種の控えに同じ値が実在するか**を見る。
      控えには出典URL・逐語・判断者・決めた日が入っており、
      記録するときに機械が出典を取りに行って照合している。

    ★slug が渡されないときは通さない★（fail-closed）。
    """
    if not (isinstance(row, dict)
            and row.get("_from") == "confirmed_values"):
        return False
    if not slug:
        return False                     # ★どの機種の控えを見ればよいか分からない★
    field = row.get("_field")
    if not field:
        return False                     # ★どの項目の控えかが分からない★
    recs = records if records is not None else _2ai_records(slug)
    rec = (recs or {}).get(field)
    if not rec:
        return False                     # ★その項目の控えが実在しない★
    got = _core(row)
    val = (rec or {}).get("value")
    # ★★完全一致だけを通す★★（2026-08-24・Codexの6回目）
    #   ★直す前は「内側の value が一致すれば真」も許していた★ので、
    #   控えの正しい値を内側に置いたまま、**外側に別の表示値を足せた**。
    #   （例：控えは 1000G 天井、外側に amount=9999 を足す
    #     → 照合は内側だけを見て通り、記事は外側の 9999 を出す）
    #   ＝読者への誤情報経路。余分な鍵がある形は拒否する。
    #   控えの値そのもの（辞書）／値を包んだ形（{"value": ...}）だけを認める。
    return _core(val) == got or {"value": val} == got


def _tag(row, key: str = "basis", slug: str = "", records=None) -> str:
    """★その値に付ける名乗り★（行ごと渡す＝根拠の出どころを見分けるため）"""
    if _confirmed_by_2ai(row, slug, records):
        return ""
    return _basis_tag((row or {}).get(key))

def _has_single_source(items) -> bool:
    """その箱に「単独確認」の値が1つでも混ざっているか。"""
    for c in (items or []):
        if not isinstance(c, dict):
            continue
        for k in ("basis", "games_basis", "rate_basis"):
            if str(c.get(k) or "") == "SINGLE_NEAR_RELEASE":
                return True
    return False


def _cz_note(czs) -> str:
    """CZの表の注記。★単独確認が混ざったときだけ断りを足す★"""
    base = ("確認が取れたCZのみを載せています。"
            "全種類をまとめたものではありません。")
    return (base + SINGLE_SOURCE_NOTE) if _has_single_source(czs) else base


PENDING_TEXT = "未確認（確認でき次第掲載します）"

# ★ゲームの流れの定型文の結び★（2026-10-15）
#   ★直す前は「AからBへ進みます」と言い切っていた★＝出典が「チャンス」「期待」と
#   書いている確率的な流れまで、必ずそうなるように読めた（dmm_5086 のレア役→CZ など）。
#   「進む流れがあります」は、必ず進む流れにも、確率で進む流れにも嘘にならない。
GAMEPLAY_VERB = "へ進む流れがあります"
GAMEPLAY_VERB_OLD = "へ進みます"


def upgrade_gameplay_line(s: str) -> str:
    """★古い結びで書かれたゲームの流れの行を、いまの結びに直した姿★

    ★見るのは定型文の形だけ★＝「**A**から**B**へ進みます」＝太字の閉じのすぐ後ろの
    「へ進みます」で、その手前に「**から**」があるもの。1回だけ置き換える。
    ★「**から**」も条件にする★（Codex review235）＝太字の直後に結ぶ手書きの文
    （「CZ成功後は**メインAT**へ進みます。」）まで古い定型文と読まないため。
    """
    old = "**" + GAMEPLAY_VERB_OLD
    if not isinstance(s, str) or old not in s:
        return s
    if "**から**" not in s[:s.find(old)]:
        return s
    return s.replace(old, "**" + GAMEPLAY_VERB, 1)
# ★以前の文言★（既に公開した記事に入っている。未確認として扱い続ける）
PENDING_TEXT_OLD = "未確認です。確認でき次第、この欄に掲載します。"
# ★天井が全部そろったと言えないときの断り書き★（比較の対象外にする）
CEILING_PARTIAL_NOTE = ("ほかにも天井がある場合、確認が取れていないものは"
                        "掲載していません。")
# 箱の中の1項目だけが未確認のとき（例: 機械割）に、その欄へ入れる文言
PENDING_ITEM = "未確認（確認でき次第掲載します）"
# ★未確認と見なす文言★（新旧どちらも。ここが唯一の一覧）
PENDING_TEXTS = (PENDING_TEXT, PENDING_TEXT_OLD)
def seo_title(name: str, ceiling_known: bool, target_shown: bool) -> str:
    """★新台の検索向けの題名★＝載っている中身だけを名乗る（2026-11-10・洗い出し2回目）

    直す前は作ったときの「スペック・基本情報」のままで、天井や狙い目が載ったあとも変わらなかった。
    ★載っていないものは名乗らない★（天井が無いのに「天井」・狙い目が出ていないのに「狙い目」と書かない）。
    """
    if target_shown:
        return f"{name} 天井・狙い目"
    if ceiling_known:
        return f"{name} 天井・スペック"
    return f"{name} スペック・基本情報"


# ★★「無い」と確かめた欄の決まり文句★★（2026-11-10）＝2AIが独立2出典で「無い」と記録したときだけ使う
RESET_NONE_TEXT = "**この機種に、設定変更（リセット）で有利になる仕組みはありません。**"
CZ_NONE_TEXT = "**この機種にCZ（チャンスゾーン）はありません。**"
TARGET_NONE_TEXT = "**この機種には天井が無いため、ゲーム数で狙う目安はありません。**"


def is_pending_body(body) -> bool:
    """★この箱は「中身が無い（未確認）」か★（2026-08-12・依頼160のP2-7）

    プリレンダ・ブラウザ・最終DOM検査の3か所が別々に文言を持っていて、
    文言を変えたときに**片方だけ**が直り、目印が食い違って公開が止まった。
    """
    if not isinstance(body, list):
        return False
    got = [x.strip() for x in body if isinstance(x, str) and x.strip()]
    return len(got) == 1 and got[0] in PENDING_TEXTS

# 記事に必ず用意する「箱」（確認できたものから中身が入る）
#   ★並びは CLAUDE.md の IDEAL_ORDER に合わせる★
#
# ★★新台と既存記事で、同じ並びにした★★（2026-09-18・運営者の指示）
#   ＞ 項目は多いほうがいいね　そっちでまとめて
#   ★直す前は別のリストだった★＝
#     新台 … 7箱（ゲーム性・確認できたCZが有り、狙い目の根拠・ヤメ時・
#            立ち回りのコツ・モード/ゾーンが無い）
#     既存 … 10項目（逆の顔ぶれ）
#   ＝★新台が育っても、既存記事の形にならなかった★。
#   正本＝`_design/items_2ai_2026-09-18.md`
SECTION_ORDER = ("天井・恩恵", "基本スペック", "当サイトの狙い目",
                 "朝一・リセット情報", "狙い目の根拠", "ヤメ時の判断",
                 "立ち回りのコツ", "ゲーム性", "確認できたCZ",
                 "設定示唆まとめ")


RUMOR_SECTION = {
    "title": "噂・未確定情報",
    "type": "rumor",
    # ★「噂はありません」と書かない★（Codex指摘5）
    #   噂を調べていないのに「無い」と書くのは、確認していないことの断定になる。
    "body": ["**噂・公式未確認**の情報は、当サイトで確認が取れるまで掲載しません。"],
}


# 表で中身を出す箱（本文が空でも表があればよい）
# ★モード・ゾーンはここに入れない★（2026-09-02・通し確認が捕まえた）
#   この名簿は「★必ず表が要る箱★」。モード・ゾーンは
#     HAS            … 表を出す
#     NONE_CONFIRMED … ★本文だけ★（「…はありません」）
#   の2つの形を取るので、入れると「無い」の形が必ず断られる。
#   ★入れなくても守りは働く★＝中身が空なら「箱の中身がありません」で断る。
TABLE_SECTIONS = ("確認できたCZ", "設定示唆まとめ", "基本スペック")

# ★★モード・ゾーンの箱★★（2026-09-02・台帳#523の②・運営者の要望）
#   ★打ち手が読む順★＝天井 → いまどこ → 何Gから → どこでやめる。
#   2番目（いまどの状態か）が丸ごと無かったので、
#   「650Gから狙い目」の**なぜ**が読めなかった。
MODE_TITLE = "モード・ゾーン"
# ★「無い」ときははっきり書く★（運営者の指示）＝
#   設定狙い専用機に「未確認」と出すと、
#   ★読者が「調べれば何かある」と誤解する★。
NO_MODE_TEXT = "この機種には、狙い方が変わるモード・ゾーンはありません。"
# ★表に添える一文★（Codexのレビュー34）＝
#   片方だけ確認できている状態（モードはある／ゾーンは未確認）で、
#   ★表だけ見ると「ゾーンは無い」と誤解される★。
MODE_NOTE = "確認できたモード・ゾーンのみ掲載しています。"

# ★★任意の箱と、その入る位置★★（2026-09-02）
#   ★必須（SECTION_ORDER）にしない★＝
#   未確認のときは欄ごと出さない（運営者の判断）。
#   必須にすると、既存の記事すべてに空の箱を足すまで公開が止まる。
#   位置＝「基本スペック」の次（打ち手が読む順に合わせる）。
OPTIONAL_SECTIONS = ((MODE_TITLE, 2),)


def mode_box_for(slug: str, corpus=None, grid_fp=None):
    """★控えがあれば、その機種のモード・ゾーンの節を作る★（2026-09-02）

    ★控えが無ければ None★＝欄ごと出さない（運営者の判断）。
    ★証拠の集合が変わっていれば、控えは使わない★
      （下位ページが1本増えただけで「無い」は覆るため）。

    corpus … いまの証拠の集合。★渡されなければ控えを使わない★
    grid_fp … ★呼んだ側が使ったページを取り直して確かめた grid の控えの指紋★（mode_apply.grid_pages_now）。
      ★いまの控えがこの指紋と同じときだけ表を足す★（Codex review360 の3＝確かめたあとに控えが差し替わっても
      確かめていない表を載せない）。無ければ足さない（fail-closed＝古い判断で書かない）。
    """
    if not slug or not isinstance(corpus, dict):
        return None
    try:
        import mode_verdict as _mv
    except Exception:                                        # noqa: BLE001
        return None                      # ★道具が無い環境では何も出さない★
    m, mv = _mv.verdict(slug, "mode", corpus)
    z, zv = _mv.verdict(slug, "zone", corpus)
    st = _mv.box_state(m, z)
    if st != "HAS":
        return mode_section(st)
    tbls = []
    for v in (mv, zv):
        if isinstance(v, dict) and isinstance(v.get("table"), dict):
            tbls.append(v["table"])
    # ★★当たりやすいゲーム数の表（grid）★★（2026-12-08）＝控えが使えて、呼んだ側が使ったページを
    #   取り直して同じだと確かめた控え（grid_fp）のときだけ足す。★確かめていなければ足さない★（fail-closed）
    if grid_fp:
        g, gv = _mv.grid_verdict(slug, corpus)
        if g == "HAS" and isinstance(gv, dict) and gv.get("fp") == grid_fp:
            tbls.append(grid_table(gv["table"]))
    return mode_section("HAS", tbls)


def grid_table(table: dict) -> dict:
    """★控えた grid の表（headers・rows・scope）を、記事の表の形にする★（小見出しと凡例は決まった形＝mode_grid）"""
    import mode_grid as _mg
    return _mg.to_article(table)


def mode_section(box_state: str, tables=None):
    """★控えた判断から、記事の節を作る★（2026-09-02）

    box_state … HAS / NONE_CONFIRMED / UNKNOWN
                （★決めるのは mode_verdict.box_state★＝ここでは決めない）

    返り: 節の辞書 ／ ★UNKNOWN のときは None（欄ごと出さない）★
    """
    st = str(box_state or "")
    if st == "UNKNOWN":
        return None                      # ★欄ごと出さない★（運営者の判断）
    if st == "NONE_CONFIRMED":
        return {"title": MODE_TITLE, "body": [NO_MODE_TEXT]}
    if st != "HAS":
        raise ValueError(f"知らない状態です: {box_state!r}")
    rows = []
    for tb in (tables or []):
        if not isinstance(tb, dict):
            raise ValueError("表の1件が辞書ではありません")
        rows.append(tb)
    if not rows:
        # ★「ある」のに中身が無いなら出さない★（空の表を出さない）
        return None
    out = []
    import mode_grid as _mg
    sp = _mg.section_problems(rows)
    if sp:
        raise ValueError("当たりやすいゲーム数の表: " + " ／ ".join(sp[:3]))
    for tb in rows:
        if _mg.is_grid(tb):
            # ★grid は形を確かめてそのまま★（凡例は grid の決まった文・MODE_NOTE は付けない）
            gp = _mg.problems(tb)
            if gp:
                raise ValueError("当たりやすいゲーム数の表の形が違います: " + " ／ ".join(gp[:3]))
            out.append(dict(tb))
            continue
        one = {"headers": [str(x) for x in (tb.get("headers") or [])],
               "rows": [[str(c) for c in r] for r in (tb.get("rows") or [])]}
        if not one["headers"] or not one["rows"]:
            raise ValueError("表に見出しか行がありません")
        for r in one["rows"]:
            if len(r) != len(one["headers"]):
                raise ValueError("行の列数が見出しと違います")
        if tb.get("label"):
            one["label"] = str(tb["label"])
        # ★添える一文は必ず付ける★（部分確認の誤解を防ぐ）
        one["note"] = MODE_NOTE
        out.append(one)
    return {"title": MODE_TITLE, "type": "table", "tables": out}


ADDED_SECTIONS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "assets", "data", "added-sections.json")


def added_section_titles(slug: str, path: str = None) -> list:
    """★大手と比べて2AIが足した欄の名前（add_items）★＝リポジトリの中の一覧（CIでも同じ答えになるように）

    無ければ空。★壊れていたら例外★（黙って「足した欄なし」と読むと、足した欄のある記事が契約違反で止まる）。
    """
    p = path or ADDED_SECTIONS
    if not os.path.isfile(p):
        return []
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or not all(isinstance(v, list) and all(isinstance(x, str) for x in v)
                                          for v in d.values()):
        raise BuildError("added-sections.json の形が違います（slug → 欄の名前の並び）")
    return list(d.get(str(slug or ""), []))


def expected_titles(detail) -> list:
    """★この記事に出るはずの箱の並び★（噂の箱は中身があるときだけ）

    （2026-08-12・依頼160のP0-5）
    公開の関所・最終DOM検査・記事データの検査の**3か所**が
    それぞれ並びを組み立てていたので、噂の箱を任意にしたときに
    記事データ側だけが直り、**公開できない**状態になった。
    ★数え方を変えるなら、数える場所は1つにする★
    """
    want = list(SECTION_ORDER)
    if not isinstance(detail, dict):
        return want
    titles = [x.get("title") for x in (detail.get("sections") or [])
              if isinstance(x, dict)]
    # ★★任意の箱は「在るときだけ」数える★★（2026-09-02・台帳#523の②）
    #   ★未確認なら欄ごと出さない★（運営者の判断）ので、
    #   必須にはできない。噂の箱と同じ扱いだが、
    #   ★入る位置が途中★（基本スペックの次）なので差し込む。
    for _title, _pos in OPTIONAL_SECTIONS:
        if _title in titles:
            want = want[:_pos] + [_title] + want[_pos:]
    # ★★大手と比べて2AIが足した欄は、在るとき噂の欄の前に数える★★（2026-11-10・add_items）
    _added = added_section_titles(detail.get("slug"))
    want = want + [x for x in titles if x in _added and x not in want]
    if titles and titles[-1] == RUMOR_SECTION["title"]:
        want = want + [RUMOR_SECTION["title"]]
    return want


# ★Unicodeが「既定で無視してよい」と定めた文字★（Default_Ignorable_Code_Point）
#   ★こちらが決めた名簿ではない★＝Unicodeの定義を**写したもの**。
#   `unicodedata` はこの性質を持たないので、範囲で書く。
#   ★★写した時点の版＝Unicode 17.0★★（2026-09-03・Codexの6回目）
#     ★「Unicodeの定義そのものだから増やす必要がない」は誤りだった★＝
#     Unicode自身がこの性質に安定性の保証を置いていない。
#     版が上がったら公式の DerivedCoreProperties.txt と照合し直す。
_IGNORABLE_UCD = "17.0"
_IGNORABLE = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C),
    (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F),
    (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F),
    (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)
# ★字形を持つ分類★＝これが1つも無ければ、読者には何も見えない。
#   L=文字 / N=数字 / P=約物 / S=記号
_GLYPH = ("L", "N", "P", "S")


def _ignorable(ch: str) -> bool:
    o = ord(ch)
    return any(a <= o <= b for a, b in _IGNORABLE)


def visible_text(t, markdown: bool = True) -> str:
    """★読者に見える文字だけを取り出す★（2026-09-03・Codexの4〜5回目）

    ★「元データが非空」では足りない★＝`"** **"` は非空だが、
    描画すると `<strong> </strong>` になり**読者には何も見えない**。

    ★★読者が見るのはJS側の描画★★（2026-09-03・Codexの5回目の指摘1）＝
      Python の `md()` は先にHTMLをエスケープするが、JS はしない。
      そのため `&nbsp;` `<br>` `<!--x-->` は
      **Pythonでは文字・JSでは空**になる。
      ★JS側のほうが厳しい★（JSで文字が出るものは Python でも必ず出る）
      ので、こちらを基準にする。

    ★見えない字は数えない★（Codexの5回目の指摘2）＝
      ①Unicodeが「既定で無視してよい」と定めた文字を落とす
      ②残りに**字形を持つ分類**（L・N・P・S）が1つも無ければ空とみなす
      ＝異体字セレクタ・結合文字・ハングル埋め字も落ちる。
      ★名簿ではなくUnicodeの定義★なので、こちらで増やす必要がない。
    """
    if not isinstance(t, str):
        return ""
    # ①強調（★型によって変換するかが違う★・2026-09-03・Codexの6回目の指摘4）
    #   body と `type:"table"` … `md()` を通す → `** **` は空になる
    #   `type:"settei"`        … 通さない     → `** **` はそのまま見える
    #   ★JSはどちらも生のHTMLとして innerHTML に入れる★ので、
    #   違いは**強調の変換をするかどうかだけ**。
    h = (re.sub(r"\*\*([^*]+?)\*\*", r"<strong>\1</strong>", t)
         if markdown else t)
    # ②コメントを落とす（JSはコメントとして解釈するので何も出ない）
    h = re.sub(r"<!--.*?-->", "", h, flags=re.S)
    # ③タグを落とす
    h = re.sub(r"<[^>]*>", "", h)
    # ④実体参照を戻す（JSはHTMLとして解釈する）
    h = _html.unescape(h)
    # ⑤見えない字を落とし、空白は空白にそろえる
    out = []
    for ch in h:
        if _ignorable(ch):
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Cc"):
            continue
        out.append(" " if cat.startswith("Z") else ch)
    plain = "".join(out).strip()
    # ⑥字形を持つものが1つも無ければ、読者には何も見えない
    if not any(unicodedata.category(ch)[0] in _GLYPH for ch in plain):
        return ""
    return plain


# ★表を描く型★（2026-09-03）＝描画側の分岐と一致していること。
#   `build_machine_pages.render_section` と machine.html のどちらも、
#   この2つ以外では `tables` / `rows` を一切描かない。
#   ★一致は対照実験が毎回確かめる★（描画側が変わったら落ちる）。
#
#   ★★型の中では、2つは完全には同じでない★★
#   （2026-09-03・Codexの4回目の指摘3。★自分で再現した★）
#     `type:"settei"` で `tables: []`（空配列）のとき
#       Python … `if tables:` は偽 → **直下の rows を描く**
#       JS     … `!section.tables` は偽 → **描かない**
#   ★実データには0件★だが、★書いてあることが事実と違うのは残さない★。
#   ★契約は0に倒れる★（`_settei_renderable_rows` は `tables is not None`
#   を優先する）ので、この形は「中身なし」として止まる＝安全側。
#   ★食い違いそのものは監査56の対照実験が毎回見張る★。
TABLE_TYPES = ("table", "settei")


def renderable_tables(sec) -> int:
    """★その節の表に、実際に文字が出る行がいくつあるか★（2026-09-03）

    ★「表があるか」では足りない★（Codexの指摘）＝
      `tables: [{}]` は真なので「中身あり」と判定され、
      ★見出しだけで本文のないページ★が公開を通った（自分で再現済み）。

    ★同じ規則を2か所に書かない★＝数え方は
    `recheck._settei_renderable_rows()` が持っている
    （描画側と同じ順で見る／空セルだけの行は0行と数える）。

    ★読めないときは0★＝形が想定外なら「中身なし」に倒す（fail-closed）。

    ★★型を書かない表は数えない★★（2026-09-03・Codexの3回目の指摘）＝
      描画側（`build_machine_pages.render_section` と machine.html）は
      **`type` が `table` か `settei` のときしか表を描かない**。
      型を書かずに本物の行を入れると、契約は「中身あり」と数えるのに
      ★読者には見出ししか出ない★（自分で再現した）。
      ★これは名簿ではなく描画側の分岐そのもの★なので、
      `TABLE_TYPES` が実際の描画と一致することを対照実験で確かめる。
    """
    if not isinstance(sec, dict) or sec.get("type") not in TABLE_TYPES:
        return 0
    # ★★`table` は `tables` しか読まない★★（2026-09-03・Codexの4回目の指摘1）
    #   ★直す前は型を区別せず `_settei_renderable_rows` に渡していた★ので、
    #   `type:"table"` + 直下 `rows` が「1行ある」と数えられた。
    #   描画器（PythonもJSも）は `table` では `section.tables` しか読まないので、
    #   ★読者には見出ししか出ない★（自分で再現した）。
    #
    #   ★★規則は「渡す形」で表す★★（2026-09-03・Codexの5回目の問い③）＝
    #   ★直す前は `tables is None` をここで見ていた★が、
    #   渡した先も `tables is not None` を見ており、
    #   **同じことを2か所で別々に判断していた**（いまは同じ結果だが将来ずれる）。
    #   いまは `rows` を外した写しを渡すだけ＝
    #   「table は直下の rows を読まない」はここにしかなく、
    #   数え方は今までどおり `_settei_renderable_rows` だけが持つ。
    if sec.get("type") == "table":
        sec = {k: v for k, v in sec.items() if k != "rows"}
    try:
        import recheck as _rc
    except Exception:                     # noqa: BLE001
        # ★読めないときは表の有無で判断しない★＝
        #   ここで「中身あり」に倒すと、この守りが黙って消える。
        return 0
    try:
        n, why = _rc._settei_renderable_rows(sec if isinstance(sec, dict) else {})
    except Exception:                     # noqa: BLE001
        return 0
    if why:
        return 0
    return int(n or 0)


def article_contract_problems(detail) -> list:
    """★記事データが「箱だけの骨組み」になっていないか★

    （2026-08-04・Codex82回目の指摘2。タイトルだけ残して本文を空にすると、
      描き直した期待値も同じく空になるので、突き合わせでは気づけなかった）
    ★中身が無い箱は「未確認」と書いてあること★を要求する。
    """
    if not isinstance(detail, dict):
        return ["記事データが辞書ではありません"]
    # ★噂の箱は中身があるときだけ★（2026-08-12・運営者決定）
    #   噂や小ネタは**無い機種のほうが多い**。空の箱を必ず置くと、
    #   読者には「何かあるのに載せていない」に見える。
    want = expected_titles(detail)
    if not isinstance(detail.get("slug"), str) or not detail["slug"]:
        return ["記事データに slug がありません"]
    secs = detail.get("sections")
    if not isinstance(secs, list) or not all(isinstance(x, dict) for x in secs):
        return ["記事データの sections が節の配列ではありません"]
    if [x.get("title") for x in secs] != want:
        return [f"記事の箱が契約と違います"
                f"（{[x.get('title') for x in secs]} / {want} のはず）"]
    ng = []
    for sec in secs:
        title = sec.get("title")
        # ★★「元データが非空」ではなく「読者に文字が出るか」★★
        #   （2026-09-03・Codexの4回目の指摘2。★自分で再現した★＝
        #     `body: ["** **"]` は非空だが `<strong> </strong>` になり、
        #     読者には何も見えない。PythonもJSも同じ空表示を作る）
        body = [x for x in (sec.get("body") or [])
                if isinstance(x, str) and visible_text(x)]
        # ★★「表がある」ではなく「文字が出る行がある」で見る★★
        #   （2026-09-03・Codexの指摘。★自分で再現した★＝
        #     `tables: [{}]` は真なので中身ありと判定され、
        #     見出しだけで本文のないページが公開を通った）
        tables = renderable_tables(sec)
        if title == RUMOR_SECTION["title"]:
            # ★出すなら中身が要る★（決まり文句だけの箱は作らない）
            if sec.get("type") != "rumor" or not body:
                ng.append("噂の箱に中身がありません（無いなら箱ごと出さない）")
            continue
        if not body and not tables:
            ng.append(f"箱の中身がありません（未確認と書くこと）: {title}")
            continue
        # ★新旧どちらの文言も「未確認」★（2026-08-12・依頼161）
        #   ここだけ新しい文言を直接見ていたので、古い文言の記事
        #   （ssb1・prskkm の「確認できたCZ」「設定示唆まとめ」）が
        #   **公開の関所と最終監査で拒否**されていた（実データで再現）。
        pending_only = is_pending_body(body)
        if not tables and not pending_only and any(x in PENDING_TEXTS
                                                   for x in body):
            ng.append(f"未確認の文が中身に混ざっています: {title}")
        # ★CZが無いと2AIが確かめた箱は、決まり文句1つだけでよい★（2026-11-10）
        if title in TABLE_SECTIONS and not tables and not pending_only \
                and body != [CZ_NONE_TEXT]:
            ng.append(f"表の箱なのに表も未確認表示もありません: {title}")
    return ng


class BuildError(RuntimeError):
    pass


# ★P-WORLDの機種ページ★（2026-08-12・新台の見つけ方をここ一本にした）
_PWORLD_MACHINE = re.compile(
    r"^https?://(?:www\.)?p-world\.co\.jp/machine/database/(\d{1,7})/?$")
# ★DMMぱちタウンの機種ページ★（2026-08-16・台帳#376）
#   規約でP-WORLDへ通信できなくなったので、同定の正はDMMへ移した。
#   ★ホスト・道筋・IDを厳しく見る★（末尾だけ見ると別サイトのURLでも
#   同じslugを作れてしまう＝Codex依頼212の指摘5）
_DMM_MACHINE = re.compile(
    r"^https?://p-town\.dmm\.com/machines/(\d{1,7})/?$")


def slug_from_url(official_url: str) -> str:
    """ページのURLから slug を作る。★名前から作らない★

    名前から作ると表記ゆれで揺れるし、読み方を機械が決めることになる。
    URLは機種ごとに1つなので安定する。

    ★P-WORLDは機種IDが数字なので `pw_<機種ID>` にする★（2026-08-12）
      末尾をそのまま使うと数字だけの slug になり、
      英字で始まる決まりに合わずに止まっていた。
      機種IDは変わらないので、URLと同じくらい安定した名前になる。
    """
    u = str(official_url or "").strip()
    # ★DMMが今の正★（2026-08-16・台帳#376）。移行前の pw_ は
    #   scripts/slug_binding.py の対応表だけが結びつける（増やせない表）。
    m = _DMM_MACHINE.match(u)
    if m:
        return "dmm_" + m.group(1)
    m = _PWORLD_MACHINE.match(u)
    if m:
        return "pw_" + m.group(1)
    tail = official_url.rstrip("/").rsplit("/", 1)[-1].lower()
    tail = re.sub(r"[^a-z0-9_]", "_", tail).strip("_")
    if not _SLUG_OK.match(tail):
        raise BuildError(f"URLから slug を作れません: {official_url}")
    return tail


def _fmt_day(ymd: str) -> str:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", str(ymd or ""))
    return (f"{m.group(1)}年{int(m.group(2))}月{int(m.group(3))}日"
            if m else str(ymd or ""))


def _fmt_release(ymd: str) -> str:
    """登場時期の一文（2026-08-12・運営者決定／2026-09-02に文体をそろえた）。

      日まで分かる   → 2026年10月5日
      月までしか無い → 2026年10月頃（曖昧なままでよい）

    ★「登場時期は…です」の組み立ては呼び出し側★（2026-09-03）＝
      ここで文にすると、基本スペックの表が
      「登場時期｜登場時期は…です」と★項目名が二重★になる（試験が捕まえた）。

    ★「導入予定」とは書かない★＝導入後に嘘になる語なので検査で止まる。
    ★★「です」で終える★★（2026-09-02・運営者の判断「Aで。」）＝
      ★直す前は体言止め★（「…10月5日 導入。」）だったので、
      機械が作った時点で文体の決まりから外れ、
      ★導入日が細かくなるたびに育成が取り消されていた★（台帳#552）。
    """
    t = str(ymd or "")
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", t)
    if m:
        return f"{m.group(1)}年{int(m.group(2))}月{int(m.group(3))}日"
    m = re.match(r"^(\d{4})-(\d{2})$", t)
    if m:
        return f"{m.group(1)}年{int(m.group(2))}月頃"
    return t


# 本人性の結び付け方（どの公式ページで確かめたか）
#   ★PWORLD_MACHINE_PAGE★（2026-08-12）＝P-WORLDの機種ページ（機種IDが身元）
#   ★DMM_MACHINE_PAGE★（2026-08-16・台帳#376）＝DMMの機種ページ
#     規約でP-WORLDへ通信できなくなったので、同定の正はこちら。
#     ★ここに足さないと、新台は公開の関所で必ず止まる★
#     （移行した7機種を育てるときも同じ場所で止まる）
IDENTITY_BINDINGS = ("OFFICIAL_PRODUCT_PAGE", "MAKER_LIST_CARD",
                     "PWORLD_MACHINE_PAGE", "DMM_MACHINE_PAGE")


def _emit_schema() -> str:
    """新台を発行するときの判定書の版（★置いてよい版であること★）

    ★版そのものは `page_decision.EMIT_SCHEMA` の1か所★（2026-08-26）
      ここでは「いま置いてよい版か」だけを確かめる。
      ★確かめないと「作れるが machine_class が拒否する」機種を毎晩作り、
        エラーも出ずに公開0件が続く★（2026-08-22に5日続いた型）。
    """
    if _pd.EMIT_SCHEMA not in _pd.ENABLED_PUBLICATION_SCHEMAS:
        raise BuildError(
            f"発行しようとしている版 {_pd.EMIT_SCHEMA!r} は、いま machines.json に"
            f"置けません（置いてよい版: {_pd.ENABLED_PUBLICATION_SCHEMAS!r}）"
            "／★このまま作ると、公開0件が黙って続きます★")
    return _pd.EMIT_SCHEMA


def build_machine(slug, name, maker, official_url, release, material,
                  identity_binding: str = "", identity_evidence_ref: str = "") -> dict:
    """machines.json に足す1件を作る。★確認できた項目だけ★

    identity_binding: 個別ページで確かめたのか、同じ公式の一覧カードで
      確かめたのか（2026-08-04・台帳#209）。★どちらも公式だが粒度が違う★ので
      機械可読に残す。
    """
    require_basis(material, slug)    # ★根拠の無い値は公開しない★
    ident = {"manufacturer_id": maker, "official_product_url": official_url,
             "announced_name": name, "identity_tier": "CATALOG_BOUND"}
    if identity_binding:
        if identity_binding not in IDENTITY_BINDINGS:
            raise BuildError(f"知らない本人性の結び付け方です: {identity_binding!r}")
        ident["identity_binding"] = identity_binding
        if identity_evidence_ref:
            ident["identity_evidence_ref"] = str(identity_evidence_ref)[:120]
    # ★★導入日は必ず入れる★★（2026-08-29・運営者の指示）
    #   > 「新台追加のときに導入日いれるようにしておいてね
    #   >   もう今の時点でないものは諦めるけど。」
    #   ★なぜ要るか★＝トップページの並び順（人気20位以降）が導入日順で、
    #   ★機械が読める導入日を持たない機種は並べられない★。
    #   実測（2026-08-29）＝旧方式120機種のうち98機種が持っていなかった。
    #   ★これから作る新台では二度と欠けさせない★
    #   （DMMのカレンダーは必ず年月を持っているので、無いのは異常）。
    if not str(release or "").strip():
        raise BuildError(
            "★導入日が分かりません★（新台には必ず入れます）"
            "／DMMのカレンダーか名鑑2票から取り直してください")
    ident["market_release_date"] = release
    code = (material.get("adopted") or {}).get("model_code")
    if code:
        ident["regulatory_model_code"] = code["value"]
        ident["identity_tier"] = "CATALOG_CODE_MATCHED"
        ident["_model_code_sources"] = code["sources"]
    elif (obs := material.get("observed_model_code")):
        # ★1出典しか無い型式も同定の手がかりとして残す★（2026-08-09・依頼130 P1-2）
        #   型式を載せているのは P-WORLD だけなので、これを捨てると
        #   「どの型式のページを見て作ったか」が後から分からなくなる。
        #   ★採用値ではないので regulatory_model_code には入れない★
        ident["observed_model_code"] = obs["value"]
        ident["_observed_model_code_sources"] = obs.get("sources") or []
    # ★判定書（PageDecision）を機種行に焼き込む★（2026-08-04・Codex71〜72回目）
    #   「先行/完成」の宣言をやめ、検索に載せるかは判定書が決める。
    #   status は書かない（旧契約との同居は machine_class が拒否する）。
    # ★★新台は v2 で判定する★★（2026-08-25・Codexの27回目）
    #   ★v1 は at:/cz: を必ず要求する★ので、ノーマル機（完全告知の
    #   ボーナスタイプ）は材料が全部揃っても永久に検索へ載せられなかった。
    #   v2 は機種の型ごとに線を変える。★型が不明なら載せない★（理由も残る）。
    # ★★版は1か所で決める★★（2026-08-26・Codex31〜32回目）
    #   ★名乗りと判定書を別々に決めない★＝片方だけ切り替えると
    #   「名乗りと中身の食い違い」を発行側で作れる（今回止めたばかりの穴）。
    _emit = _emit_schema()
    decision = _pd.decide_for_schema(material, _emit)
    return {
        "slug": slug,
        "name": name,
        # ★未確認のことを固定値で書かない★（Codex指摘5・自分で確認）
        #   以前は全機種を「スマスロAT」とし、SEOタイトルも「天井・狙い目」と
        #   していた。AT機でない新台を処理した時点で明確な誤情報になるし、
        #   天井を1つも載せていないのに「天井」と名乗るのもおかしい。
        "seo": {"title": seo_title(name, bool(((material or {}).get("ceilings") or {}).get("adopted")), False)},
        "info": "",
        # ★狙い目は当サイトの判断なので、確認が取れるまで空にしない・書かない★
        "strategy": "",
        "aliases": [],
        # ★★v2の発行は、配線が全部そろうまで止める★★（2026-08-26・Codexの28回目）
        #   ★画面側（index.html / machine.html / meta-auto.js）と
        #     公開物の生成（build_public_data / apply_indexing_policy 等）が
        #     まだ v1 しか知らない★ので、v2 で出すと
        #     **解析待ちの表示が出ず、完成記事に近い顔で読者に出る**。
        #   ＝いま v2 の機種は0件なので実害は出ていないが、
        #     今夜の新台からその状態になるところだった。
        #   ★配線がそろったら SCHEMA_V2 へ戻す★（判定の仕組みは入っている）
        # ★発行してよい版か、ここで確かめる★（2026-08-26）
        #   ★確かめないと「作れるが machine_class が拒否する」機種を毎晩作り、
        #     エラーも出ずに公開0件が続く★（2026-08-22に実際に5日続いた型）。
        # ★名乗りは判定書自身が名乗る版を使う★（別々に決めない）
        "publication_policy": decision["schema_version"],
        "page_decision": decision,
        # ★既存の未裏取りページ（LEGACY_UNVERIFIED）と混ぜない★
        #   載せた値は出典2件で確認済み。ただし記事は網羅的ではない、という状態。
        #   （内部の検証状態＝読者向けラベルではない）
        "publish_state": "PREVIEW_VERIFIED_SUBSET",
        "release_date": release or "",
        "identity": ident,
        # ★早見表の材料（2026-08-12）★ 入るものが無ければ鍵ごと出ない
        **({"checker": ck} if (ck := build_checker(material)) else {}),
    }


# ★★記録の仕方は1か所で書く★★（2026-08-26・Codex35回目の穴1）
#   ★質問文ごとに書いていたので、`--by 2AI` のように
#     **そのまま実行すれば拒否される**書き方が3か所に残っていた★。
#   `confirmed_values.record()` は項目を問わず、公式URL・判断者2人・
#   独立2系列の出典を要求する。
def _record_howto(field: str, example: str) -> str:
    # ★★要る出典の数は項目ごとに違う★★（2026-09-05・Codexの指摘2）
    #   ★直す前は一律「2つ」と書いていた★＝`machine_profile` だけは
    #   1つでよい（運営者の決定・読者に数値として出ないため）のに、
    #   案内どおりに2つ目を探して詰まる形になっていた。
    #   ★数は名簿に書かず、本物の契約に聞く★（食い違わないように）
    try:
        _n = _cv_mod().min_sources(field)
    except Exception:                     # noqa: BLE001
        _n = 2                            # ★分からなければ厳しい側★
    _srcs = " ".join(f'--source "<URL{i + 1}>|<逐語>"' for i in range(_n))
    _need = ("**発行元の違う2つの出典**" if _n >= 2
             else "**出典1つ**（この項目は1つでよい）")
    return ("決めたら confirmed_values.py --record "
            f"--field {field} --value-file <{example} を書いたファイル> "
            "--official-url <公式URL> "
            f"{_srcs} "
            "--why <どう突き合わせたか・8文字以上> --by claude,codex "
            "で記録してください"
            f"（★公式URL・判断者2人・{_need}が要ります★）")


def _cv_mod():
    """★契約を持っている本物のモジュール★（読み込みは使うときだけ）"""
    import confirmed_values as _cv
    return _cv


# ★機械が読めなかったことを表す言い回し★（2026-08-29）
#   ★文言で分岐するのは本意ではない★が、いまはこれらが
#   `problems` の文字列としてしか残っていない。
#   ★ここを増やすときは、必ず試験も足すこと★
UNRESOLVED_MARKS = (
    ("記述はあるが採れませんでした",
     "★出典に書いてあるのに、機械が値を取り出せませんでした★"),
    ("2票に届きません",
     "★1つの出典にしか書かれていません★"),
    ("かもしれないが採れなかった語",
     "★機能の名前らしき語が見つかりましたが、中身を取り出せませんでした★"),
    # ★下位ページを全部は並べられなかった★（2026-09-08・Codexの指摘5）
    #   ★これを伝えないと「全部読んだ前提」で判断させてしまう★。
    ("下位ページを全部は並べられませんでした",
     "★読む先が全部ではありません（下位ページを並べきれていません）★"),
    # ★出典そのものが取れなかった★（2026-09-08・Codexの指摘）
    #   ★これを伝えないと、残った出典だけで「全部読んだ」ことにされる★。
    ("読めなかった出典があります",
     "★読む先が全部ではありません（取れなかった出典があります）★"),
)


def unresolved_questions(problems, urls=None, limit: int = 12,
                         complete: bool = False) -> list:
    """★機械が読めなかったものを、2AIへの質問として出す★（2026-08-29）

    ★なぜ要るのか★＝実測（2026-08-29の新台タスク）で、
    出典は取れているのに★毎回「採用=0項目」★で終わっていた。
    理由の大半は「文章はあるのに値を取り出せない」で、
    ★それが誰にも聞かれずに捨てられていた★。
    16日間・25回試して、2機種とも1文字も記事にならなかった。

    ★機械はここで値を決めない★＝
    「何が読めなかったか」と「どこを読めばよいか」を並べるだけ。
    読んで決めるのは2AI（決めた値は confirmed_values へ記録する）。

    ★返すもの★＝質問の一覧（無ければ空）
    """
    out, seen = [], set()
    # ★★「読む先が全部ではない」は必ず先に入れる★★
    #   （2026-09-08・Codexの指摘2）★直す前は問題の末尾に足していた★ので、
    #   先に12件たまると**この知らせだけが落ちた**＝
    #   いちばん材料が足りない機種で「全部読んだ前提」にさせていた。
    #   ★出典そのものを読めなかったほうも同じ★（2026-09-08・Codexの指摘）
    _INCOMPLETE = ("下位ページを全部は並べられませんでした",
                   "読めなかった出典があります")

    def _inc(p):
        return any(m in str(p or "") for m in _INCOMPLETE)

    _first = [p for p in (problems or []) if _inc(p)]
    _rest = [p for p in (problems or []) if not _inc(p)]
    for p in (_first + _rest):
        line = str(p or "").strip()
        if not line:
            continue
        for mark, jp in UNRESOLVED_MARKS:
            if mark not in line or line in seen:
                continue
            seen.add(line)
            out.append(f"{jp} → {line}")
            break
        if len(out) >= limit:
            break
    if not out:
        return []
    # ★★頼み方はシンプルに★★（2026-09-08・運営者の指示）
    #   ＞ 指示しすぎて逆に狭めてるんだよ。ざっくりでいいんだよ。
    #   ＞ この台のこれ探せ サイトはこれとこれ。こんだけでいいんだよ。
    #   ★同じAIなのだから、人が人に頼むのと同じ書き方でよい★。
    #   細かく書くほど、そこに書いてある範囲しか見なくなる。
    #   ★渡すのは「何を」と「どこを」だけ★。
    #   読む先はその機種のページ全部（呼ぶ側が本体＋下位を入れて渡す）。
    where = [str(u) for u in (urls or []) if str(u or "").strip()]
    # ★★1つの問いにまとめる★★（2026-09-08・Codexの指摘3）
    #   ★直す前は [読む先だけの見出し, 問題1, 問題2, …] を返していた★。
    #   新台側は1件ずつ別の案件として台帳へ登録し、台帳は既定で1件だけ出す。
    #   ＝★最初の案件は「読む先」だけで何を探すか書いておらず、
    #     後の案件には読む先が無い★。分かれたら意味がない。
    lines = ["以下が読み取れませんでした。出典を読んで決めてください。"]
    lines += ["  ・" + x for x in out]
    if where:
        # ★★切らない★★（2026-09-08・Codexの指摘2）
        #   ★直す前は40本で切っていた★＝なな徹は1機種で43本あるので
        #   落ちる。狙い目のページが41本目以降なら、直した意味が無くなる。
        # ★★「全部」と書くのは、本当に全部のときだけ★★
        #   （2026-09-08・Codexの指摘2の2回目）★直す前は無条件だった★ので、
        #   同じ問いの中に「★読む先が全部ではありません★」と
        #   「読む先（全部）」が同居していた。
        lines.append(("読む先（全部）: " if complete else
                      "読む先（★全部ではありません★"
                      "下位ページを含めて、その機種のページを"
                      "一通り見てください）: ") + " ".join(where))
    # ★このサイト固有の決まり★（2026-09-08・Codexの指摘6で書き戻した）
    #   ★短くするときに落としていた★＝材料が欠けていても
    #   「読んで決めてください」とだけ言うと、不完全なまま断定させる。
    lines.append("★確認できなければ決めません★"
                 "（独立した発行元2つで一致しない値は載せません）")
    return ["\n".join(lines)]


def checker_questions(material) -> list:
    """★機械が決められないことを、2AIへの質問として出す★（2026-08-12）

    運営者決定「人が直す項目をなくす。困ったら2AIで判断。
    それでも無理ならメールで知らせる」。
    黙って空にすると誰も気づかないので、必ず質問の形で外へ出す。
    """
    out = []
    adopted = material.get("adopted") or {}
    # ★★機種の型が決まっていなければ、必ず聞く★★（2026-08-25・Codexの27回目）
    #   ★決まらないと検索に載せられない★（v2では MACHINE_PROFILE_UNKNOWN）。
    #   ★黙って AT に倒さない★＝倒すと原因が隠れる。
    #   ★機械が本文を読んで決めない★＝意味の判断は2AIの仕事。
    if not ((adopted.get("machine_profile") or {}).get("value") or {}).get(
            "profile"):
        out.append(
            "★この機種の型を判断してください★"
            "（AT_CZ＝ATまたはCZを持つ／BONUS＝完全告知などのボーナスタイプ）"
            "／★決まらないと検索に載せられません★。"
            + _record_howto("machine_profile", '{"profile": "BONUS"}'))
    # ★★ボーナス確率は、機械では2出典に届かない★★（2026-08-26・実測）
    #   ★表を持っているのは1社だけ★（他の2社は別の表しか持っていない）＝
    #   `compare()` は2出典一致を要求するので、機械だけでは永久に採れない。
    #   ＝★ボーナスタイプ機が検索に載れない★（判定書v2が要求する唯一の値）。
    #   → うちの決まりどおり「機械が決められないことは質問にする」。
    _prof = ((adopted.get("machine_profile") or {}).get("value")
             or {}).get("profile")
    if _prof == "BONUS" and not (adopted.get("bonus_prob") or {}).get("value"):
        # ★★2AIが合意しても「1出典」は「2出典」にならない★★
        #   （2026-08-26・Codex34回目。★私の最初の質問文は間違いだった★＝
        #     `confirmed_values.record()` は**独立した2系列の出典**と
        #     `--by claude,codex` を要求するので、`--by 2AI` では拒否される）
        #   ＝聞くのは「第2の出典を探すこと」であって「合意すること」ではない。
        out.append(
            "★設定ごとのボーナス確率（BIG・REG・合算）について、"
            "★発行元の違う第2の出典を探してください★"
            "（いまは1社しか表を持っていません）。"
            "両方に**同じ全設定の**BIG・REGがある時だけ記録します"
            "／★合算も両方に書かれている時だけ★＝計算しない"
            "／★全設定にあるか、全設定に無いかのどちらか★。"
            "第2の出典が見つからなければ**記録しません**（載せません）。"
            "見つかったら confirmed_values.py --record --field bonus_prob "
            '--value-file <{"1": {"big": "1/273.1", "reg": "1/439.8"}, ...} '
            "を書いたファイル> --official-url <公式URL> "
            '--source "<URL1>|<逐語>" --source "<URL2>|<逐語>" '
            "--why <理由> --by claude,codex で記録してください")
    # ★★天井の有無は、型とは別に聞く★★（★型から推論しない★）
    #   実例＝X-300 は概要が「完全告知のボーナスタイプ」でも天井欄は「調査中」。
    _has_ceil = bool((material.get("ceilings") or {}).get("adopted"))
    _cs = ((adopted.get("ceiling_state") or {}).get("value") or {}).get("state")
    if not _has_ceil and not _cs:
        out.append(
            "★この機種に天井があるかを判断してください★"
            "（PRESENT＝ある／NONE＝ない）"
            "／★「ボーナスタイプだから天井なし」と決めないでください★"
            "＝別々に確かめること。"
            + _record_howto("ceiling_state", '{"state": "NONE"}'))
    ceilings = [c for c in ((material.get("ceilings") or {}).get("adopted") or [])
                if (c or {}).get("kind") == "GAME"]
    if len(ceilings) < 2:
        return out
    # ★答えがあっても、いまの候補に無ければ聞き直す★（2026-08-12・依頼163の1）
    #   出典が更新されて候補が変わったり、打ち間違いで候補に無い値を
    #   記録したりすると、**採用もされず質問も消える**（永久に空のまま）。
    picked = str(((adopted.get("checker_ceiling") or {}).get("value")
                  or {}).get("games") or "").strip()
    if picked and picked in {re.match(r"^(\d{2,5})", str(c.get("amount") or "")
                                      .strip()).group(1)
                             for c in ceilings
                             if re.match(r"^(\d{2,5})",
                                         str(c.get("amount") or "").strip())}:
        return out
    amounts = " / ".join(f"{c.get('amount')}{c.get('unit')}"
                         f"（{c.get('benefit')}）" for c in ceilings)
    return out + ["★通常時の天井はどれか判断してください★"
            f"（確認できたG数天井: {amounts}）"
            "／早見表の「天井まで残り」に使います。"
            + _record_howto("checker_ceiling", '{"games": "1000"}')]


def build_checker(material) -> dict | None:
    """早見表の材料（天井・50枚あたりG数）だけの checker を作る。

    ★入れられるものが1つも無ければ作らない★（空の器を置かない）
    ★天井は「G数の天井がちょうど1つ」のときだけ★
      通常時／AT間／スルーのように複数あるとき、どれを通常時の天井として
      扱うかは**意味の判断**なので機械は決めない。
      ★放置しない★＝決まっていなければ checker_questions() が質問を出し、
      2AIが決めて confirmed_values に記録する（運営者決定 2026-08-12）。
    """
    adopted = material.get("adopted") or {}
    out: dict = {}
    if (g50 := adopted.get("games_per_50")):
        games = (g50.get("value") or {}).get("games")
        if isinstance(games, (int, float)) and not isinstance(games, bool) \
                and 5 < games < 100:
            out["coinRate"] = games
    ceilings = [c for c in ((material.get("ceilings") or {}).get("adopted") or [])
                if (c or {}).get("kind") == "GAME"]
    mode = {}

    def _as_int(x):
        m = re.match(r"^(\d{2,5})", str(x or "").strip())
        return int(m.group(1)) if m and 0 < int(m.group(1)) <= 20000 else None

    if len(ceilings) == 1:
        # 「1000」「1000+α」どちらも 1000 として読む（+αは前兆ぶんで幅がある）
        if (v := _as_int(ceilings[0].get("amount"))) is not None:
            mode["ceiling"] = v
    elif len(ceilings) >= 2:
        # ★2AIが決めた値があればそれを使う★（2026-08-12・運営者決定）
        #   どれが通常時の天井かは意味の判断なので機械は決めない。
        #   ただし**放置もしない**＝決まっていなければ質問として出す（下）。
        picked = _as_int(((adopted.get("checker_ceiling") or {})
                          .get("value") or {}).get("games"))
        if picked is not None and picked in {_as_int(c.get("amount"))
                                             for c in ceilings}:
            mode["ceiling"] = picked
    if not out and not mode:
        return None
    out["unit"] = "G"
    out["modes"] = [{"key": "normal", "label": "通常"}]
    out["normal"] = mode
    return out


def _missing_labels(material: dict, value: dict, key: str) -> list:
    """★この表に載っていない設定★（2026-08-28・本番で誤記）

    ★材料に保存された一覧を使わない★＝2AIで確定した値は
    材料を集めたあとに足されるので、保存された一覧は古い。
    ★実害★＝6段すべてを載せている表の下に
    「この機種には設定1〜6もありますが、値が確認できていないため
      掲載していません」と書いていた。
    ★数える規則は `spec_lookup.unconfirmed_labels` の1か所★
    """
    import spec_lookup as _sl_ml
    seen = material.get("setting_labels_seen")
    if seen is None:
        # ★★古い一覧を名簿の代わりにしない★★（2026-08-28・Codexの8回目の指摘5）
        #   `setting_labels_unconfirmed` は**項目をまたいだ**一覧なので、
        #   「この表だけに無い設定」を復元できない（少なく言う側に外れる）。
        #   ★本番では必ず名簿がある★＝`spec_lookup.compare()` が毎回入れる。
        if material.get("setting_labels_unconfirmed") is not None:
            # ★名簿だけが欠けている＝作りかけの材料。黙って代用せず止める★
            raise ValueError(
                "材料に setting_labels_seen がありません"
                "（設定の名簿が無いと、表に無い設定を正しく数えられません）")
        # ★どちらも無い＝設定の名前をひとつも知らない材料★
        #   知らないものを「掲載していません」とは書けないので、注記は付けない。
        seen = []
    return _sl_ml.unconfirmed_labels(seen, {key: {"value": value}})


def payout_range_view(adopted: dict, seen=None):
    """★記事に出す「機械割の範囲」★（2026-08-27・運営者の判断）

    ①`payout_range` が採れていればそれを使う（今までどおり）
    ②無ければ、★確認済みの設定別の出玉率★の一番下と一番上を使う
      （新しい数字は作らない＝その表に載っている値をそのまま指す）

    返すもの: (低い方, 高い方, 根拠を持つ行) ／ 作れなければ None
    ★名乗りは呼ぶ側が付ける★（_t は build の中の道具なので）
    """
    rng = (adopted or {}).get("payout_range")
    if rng and isinstance(rng.get("value"), dict):
        v = rng["value"]
        return v["low"], v["high"], rng
    # ★決めるのは page_decision の1か所だけ★（判定書と記事が同じものを見る）
    # ★seen＝出典に出てきた設定の名前★（2026-10-18・ssb1）＝表の端より外に
    #   値の無い設定があれば作らない（設定2〜6だけで「全体の幅」に見せない）
    return _pd.derived_payout_range(adopted, seen=seen)


def _ceiling_base(c) -> str:
    """天井の素の見出し（数え方を入れない形）。"""
    return {"GAME": "ゲーム数天井", "CYCLE": "周期天井",
            "POINT": "ポイント天井"}.get(c.get("kind"), "天井")


def _counted_norm(c) -> str:
    """★数え方を1つの形にそろえる★（2026-09-08・Codexの再提出レビュー）

    ★なぜ要るか★＝直す前は生の文字列をそのまま見ていたので、
      「AT間」と「   」（空白だけ）が
      ★どちらも「値あり」かつ「互いに違う」と判定され★、
        ゲーム数天井（AT間）
        ゲーム数天井（   ）
      という見出しになった。この2行は監査36から見ると別見出しなので、
      ★「数え方が分からないなら区別せず止める」という決まりを破る★。
      「AT間」と「 AT間 」が別物に見える問題も同じ根。
    ★確定値の `counted` は任意項目で、空白だけの値を拒否していない★ので
      この入力は実際に届きうる。
    """
    s = unicodedata.normalize("NFKC", str(c.get("counted") or ""))
    return " ".join(s.split())


def counted_phrase(c) -> str:
    """★「（〇〇を数えます）」の文★＝整えた形で書く。空白だけなら書かない（2026-10-02）。

    ★直す前は生の文字をそのまま入れていた★＝空白だけの値だと「（   を数えます）」、
    全角の値だと見出し（整えた形）と食い違う。
    """
    n = _counted_norm(c)
    k = _counter(c)
    if n and k:
        return f"（{n}の{k}を数えます）"
    if k:
        return f"（{k}を数えます）"
    return f"（{n}を数えます）" if n else ""


def _counter(c) -> str:
    """★液晶ゲーム数／実ゲーム数★（2026-12-09・運営者「はっきり分けるようにしてね」）

    ★2AIが決まった2語で記録した但し書き（count_note）だけ★を返す（mode_grid.counter_of の1か所）。
    機械の読み取りの書き方（「液晶G数」など）は描かない＝いまある記事の行は変わらない。
    """
    import mode_grid as _mg
    # ★2AIの控えから来た行だけ★（Codex review372 の3＝原文の括弧がたまたま「（液晶ゲーム数）」だと、機械の行でも出ていた）
    if (c or {}).get("_from") != "confirmed_values":
        return ""
    return _mg.counter_of((c or {}).get("count_note"))


def _ceiling_dist(c) -> str:
    """見出しを区別する語＝「AT間」「AT間・液晶ゲーム数」「液晶ゲーム数」（区間と但し書き）"""
    return "・".join(x for x in (_counted_norm(c), _counter(c)) if x)


def _dists(group) -> list:
    """★見出しを分ける語の並び★（分けられなければ区間だけ＝今までどおり）

    ★液晶／実で分けるのは、同じ区間の行が全部どちらかを確かめているときだけ★（Codex review374 の2＝
      機械の「AT間600G」と控えの「AT間・実ゲーム数800G」を別の見出しにすると、600Gが液晶か実か分からないまま
      重複の検査を通った）。
    """
    cs = [_counted_norm(x) for x in group]
    if any(cs) and not all(cs):
        return cs                       # ★区間のある行と無い行が混ざる＝液晶／実を見出しの区別に使わない★（review375 の4）
    if all(cs.count(c) == 1 or all(_counter(x) for x, c2 in zip(group, cs) if c2 == c)
           for c in cs):
        return [_ceiling_dist(x) for x in group]
    return cs


def ceiling_labels(ceil) -> list:
    """★天井の見出しを決める唯一の場所★（本文と基本情報表が同じものを使う）

    ★なぜ1か所にするか★（2026-09-08・Codexの指摘1）＝
      直す前は本文と基本情報表が別々に見出しを作っており、
      本文だけ区別が入って、基本情報表は
      「ゲーム数天井 850G」「ゲーム数天井 600G」のまま公開されていた。
      ★監査36は本文（sections[].body）しか見ない★ので検知もできない。

    ★区別を入れるのは「同じ見出しの行が全部、互いに違う数え方を持つ」ときだけ★
      （2026-09-08・Codexの「防御の厚み」）＝
      片方だけ数え方を持つ場合に区別を入れると、
      「ゲーム数天井（AT間）」と「ゲーム数天井」に分かれて
      ★監査36を通ってしまう★のに、読者にはどちらがどちらか分からない。
      そういうときは区別を入れず、今までどおり監査36に止めさせる。
    """
    base = [_ceiling_base(c) for c in ceil]
    out = []
    for c, b in zip(ceil, base):
        group = [x for x, y in zip(ceil, base) if y == b]
        if len(group) > 1:
            # ★判定も出力も同じ正規化を通す★（片方だけだと抜ける）
            # ★液晶ゲーム数／実ゲーム数も区別に入れる★（2026-12-09＝液晶999Gと実850Gを見分ける）
            counts = _dists(group)
            # ★全員が数え方を持ち、しかも互いに違うときだけ区別する★
            if all(counts) and len(set(counts)) == len(counts):
                out.append(f"{b}（{counts[[id(x) for x in group].index(id(c))]}）")
                continue
        out.append(b)
    return out


def build_detail(slug, name, release, material, machine_row=None) -> dict:
    """記事データを作る。★集まった材料だけを表に入れる★

    ★machine_row＝その機種の機種行（machines.json の1機種分）★（2026-10-04）＝
    チェッカーの線（2AIが checker_verdict で決めたもの）がそろっていれば、
    「当サイトの狙い目」の欄・狙い目早見表の箱・指紋を target_projection から作る。
    ★本番の入口は必ず渡す★（`machine_row_wiring_problems` が4か所を見張る）。
    """
    require_basis(material, slug)    # ★根拠の無い値は記事にしない★
    # ★控えを1回だけ読む★（行ごとに読むと機種の数だけ遅くなる）
    _recs = _2ai_records(slug)

    def _t(row, key: str = "basis") -> str:
        """★この機種の控えと突き合わせたうえで名乗る★"""
        return _tag(row, key, slug, _recs)
    adopted = material.get("adopted") or {}
    facts = []
    # ★型式名は記事に書かない★（2026-08-09・運営者決定）
    #   型式は「別機種と取り違えないため」の同定に使うもので、読者が使う情報ではない。
    #   載せているのが P-WORLD だけ（実測）なので、記事に出すと
    #   「出典2件で一致した値だけ」という約束も守れない。
    #   同定に使う値は identity.regulatory_model_code に残す（読者には出ない）。
    if (_pr := payout_range_view(adopted, material.get("setting_labels_seen"))):
        _lo, _hi, _row = _pr
        facts.append(["機械割", f"{_lo}%〜{_hi}%{_t(_row)}"])
    if (g50 := adopted.get("games_per_50")):
        facts.append(["50枚あたり",
                      f"約{g50['value']['games']:g}G"
                      f"{_t(g50)}"])

    boxes = {}          # title -> section（確認できたものだけ中身が入る）
    # ★★天井が無いと確定した機種には、そう書く★★
    #   （2026-08-25・Codexの27回目）
    #   ★直す前は「未確認です。確認でき次第、この欄に掲載します。」だった★＝
    #   天井が無い機種に「確認でき次第」と書いていた（確認される日は来ない）。
    #   ★型から推論しない★＝2AIが「天井は無い」と確定させたときだけ。
    _cs = ((material.get("adopted") or {}).get("ceiling_state") or {})
    _cs_v = (_cs.get("value") or {}).get("state")
    # ★天井・恩恵★（一式で採れたものだけ。値だけでは載せない）
    ceil = (material.get("ceilings") or {}).get("adopted") or []
    if not ceil and _cs_v == "NONE":
        boxes["天井・恩恵"] = {
            "title": "天井・恩恵",
            "body": ["**この機種に天井はありません。**" + _t(_cs)]}
    elif ceil:
        body = []
        # ★★見出しが同じになる行があるときは、区別を見出しへ入れる★★
        #   （2026-09-07・台帳#581。★実際に公開が止まった★＝
        #     天井が2つある機種（AT間850G／CZ間600G）で、
        #     監査36が「同じ見出しの行が2つ＝重複」と判定して
        #     書き込みが取り消された。スマスロ リコリス・リコイルが
        #     本日導入・人気12位なのに検索へ載せられなかった）。
        #   ★監査36は正しい★＝同じ事実の言い換えが二重に入るのを止める検査。
        #   想定外だったのが「同じ見出し・違う値・違う数え方」。
        #   ★守りは一切弱めない★＝数え方が書かれていない同名の行は、
        #   今までどおり重複として止まる（本物の食い違いを見逃さない）。
        # ★★見出しは1か所で決める★★（2026-09-08・Codexの指摘1）
        #   ★直す前は本文と基本情報表で別々に作っていた★＝
        #   本文だけ「ゲーム数天井（AT間）」と区別され、
        #   基本情報表は「ゲーム数天井 850G」「ゲーム数天井 600G」のまま
        #   ページ上部に出ていた。★監査36は本文しか見ない★ので気づけない。
        #   ＝読者が850Gと600Gのどちらがどの区間か判断できない表示が
        #   公開される経路だった。
        _labels = ceiling_labels(ceil)
        for c, jp in zip(ceil, _labels):
            # ★区別が見出しへ入ったら、本文からは外す★（同じことを2度書かない）
            counted = ("" if jp != _ceiling_base(c)
                       else counted_phrase(c))
            # ★値ごとに根拠を名乗る★（2026-08-23・Codexの指摘4）
            #   ★CZの表だけ直して本文を忘れていた★＝単独確認の天井が
            #   断りなしで出る状態だった。
            body.append(f"**{jp}**：{c['amount']}{c['unit']}{counted} "
                        f"／ 恩恵：{c['benefit']}"
                        f"{_t(c)}")
        # ★断り書きは「1つしか確認できていないとき」だけ★
        #   （2026-08-12・運営者決定）
        #   天井は1機種に1つとは限らない（通常時／AT間／スルー）。
        #   1つしか載っていないと、読者は「この台の天井はこれだけ」と受け取り、
        #   **書いていないことが無いことに見える**。
        #   全部そろっている機種では不要な文なので出さない。
        # ★件数から「全部そろった」と決めない★（2026-08-12・依頼160のP0-2）
        #   通常時・AT間・スルーの3種類ある機種で2件だけ確認できたとき、
        #   件数で判断すると断り書きが消えて「これで全部」に見える。
        #   ★全部そろったと言えるのは、2AIがそう明示したときだけ★
        # ★真偽値の真だけを「全部そろった」と見る★（2026-08-12・依頼161）
        #   truthy で見ると、外から来た "false" という**文字列**でも
        #   断り書きが消える（網羅性が未確認なのに全部に見える）。
        #   ★いまこの旗を立てる処理は無い＝2AIが対話で入れたときだけ★
        # ★★「全部そろった」と言えるのは、控えに裏付けがあるときだけ★★
        #   （2026-08-24・Codexの5回目）
        #   ★直す前は材料の生の真偽値だけで断り書きが消えた★。
        #   これは「ほかにも天井があるかもしれない」という
        #   **読者を守る一文**を、誰の証跡も無しに外せるということ。
        _cflag = (material.get("adopted") or {}).get("ceilings_complete")
        _complete = ((material.get("ceilings") or {}).get("complete") is True
                     and _confirmed_by_2ai(_cflag, slug, _recs)
                     and ((_cflag or {}).get("value") or {}).get(
                         "complete") == "YES")
        if not _complete:
            body.append(CEILING_PARTIAL_NOTE)
        boxes["天井・恩恵"] = {"title": "天井・恩恵", "body": body}
        # ★本文と同じ見出しを使う★（2026-09-08・Codexの指摘1）
        for c, jp in zip(ceil, _labels):
            # ★液晶ゲーム数／実ゲーム数は基本情報表にも出す★（2026-12-09・Codex review371＝天井が1つだと
            #   見出しに区別が入らず、表には数値だけが出ていた）。見出しに入っていれば重ねない
            _k = _counter(c)
            _ks = f"（{_k}）" if _k and _k not in jp else ""
            facts.append([jp, f"{c['amount']}{c['unit']}{_ks}"
                              f"{_t(c)}"])

    # ★ATの仕様★（モードごとに分けて書く。混ぜたら誤情報）
    ats = (material.get("at_specs") or {}).get("adopted") or []
    if ats:
        body = []
        # ★確認できた項目だけを並べる★（2026-08-09）
        #   以前は「1セットG数」と「純増」が必ずある前提だった。
        #   ところが機種によっては**継続率しか公表されていない**
        #   （実例: スマスロパリピ孔明は継続率73%/81%/91%のみで、
        #   1セットG数も純増も独立2出典では取れない）。
        #   欠けた項目を空欄で書くと嘘になるので、あるものだけ書く。
        for c in sorted(ats, key=lambda x: x["mode"]):
            jp = "メインAT" if c["mode"] == "MAIN_AT" else "上位AT"
            parts = []
            if c.get("games"):
                parts.append(f"1セット{c['games']}G")
            if c.get("net"):
                parts.append(f"純増約{c['net']}枚")
            if c.get("loop_rate"):
                parts.append(f"継続率{c['loop_rate']}")
            if c.get("label"):
                jp = f"{jp}「{c['label']}」"
            # ★値ごとに根拠を名乗る★（2026-08-23・Codexの指摘4）
            body.append(f"**{jp}**：" + " ／ ".join(parts)
                        + _t(c))
        boxes["ゲーム性"] = {"title": "ゲーム性", "body": body}
        for c in sorted(ats, key=lambda x: x["mode"]):
            if not c.get("net"):
                continue
            jp = "メインAT純増" if c["mode"] == "MAIN_AT" else "上位AT純増"
            facts.append([jp,
                          f"約{c['net']}枚/G{_t(c)}"])

    # ★ゲームの流れ（数値でないもの）★（2026-08-13・台帳#344）
    #   導入前〜直後は「名前と流れが先に出て、数値は後」。数値が要る器しか
    #   無かったので、いちばん鮮度が価値になる時期に書けなかった。
    #   ★自由文は保存しない★＝2AIが構造にして記録したものから定型文を作る。
    #   ★claimには数えない★＝confirmed_values 由来は page_decision が除外する。
    flows = (material.get("gameplays") or {}).get("adopted") or []
    if flows:
        _lines = []
        for f in flows:
            _head = f"{f['when']}は" if f.get("when") else ""
            _line = (f"{_head}**{f['trigger']}**から**{f['leads_to']}**"
                     + GAMEPLAY_VERB)
            # ★根拠の名乗り★（2026-08-24・Codexの5回目＝ここだけ抜けていた）
            #   関所は通るのに表示で名乗らないと、DMM単独の行が
            #   独立2出典の値と**同じ顔で**読者に出る。
            if f.get("gains"):
                _line += "（" + "・".join(str(g) for g in f["gains"]) + "を獲得）"
            _lines.append(_line + _t(f))
        _old = (boxes.get("ゲーム性") or {}).get("body") or []
        _old = [x for x in _old if x not in PENDING_TEXTS]
        boxes["ゲーム性"] = {"title": "ゲーム性", "body": _old + _lines}

    # ★AT名との対応が付かない純増★（2026-08-13・台帳#344）
    #   出典が「純増約3.1枚or約7.4枚/G」としか書かず、どちらがメインで
    #   どちらが上位か割り当てていないとき、**モードへ割り当てない**。
    #   ★順に並べると読者が対応を推測する★ので、必ず断りを添える。
    _unmapped = ((material.get("adopted") or {}).get("at_net_unmapped") or {})
    _uv = (_unmapped.get("value") or {}).get("values") or []
    if _uv:
        _txt = ("**AT純増（AT名との対応は未確認）**："
                + "、".join(f"約{v}枚/G" for v in _uv) + _t(_unmapped))
        _cur = (boxes.get("ゲーム性") or {}).get("body") or []
        _cur = [x for x in _cur if x not in PENDING_TEXTS]
        boxes["ゲーム性"] = {"title": "ゲーム性", "body": _cur + [_txt]}

    # ★朝一・リセット★（2026-08-12・運営者決定）
    #   原文を集める側には前から話題があったのに、書く処理が無かったため
    #   **情報が揃っても永久に空のまま**だった。
    #   ★2AIが確定した値だけを書く★（機械が本文から読み取ることはしない）
    resets = (material.get("resets") or {}).get("adopted") or []
    if resets:
        body = []
        # ★★見出しが同じになる行があるときは、区別を見出しへ入れる★★
        #   （2026-09-08・罠㊺）★今朝、天井の欄で直した形が、ここに残っていた★。
        #   実際にスマスロ リコリス・リコイル（本日導入・人気12位）の
        #   書き込みが監査36に止められた
        #   （**設定変更後の天井**：250G ／ **設定変更後の天井**：600G）。
        #   ★守りは弱めない★＝区別が書かれていない同名の行は今までどおり重なる。
        _rs_same = [str(x.get("kind") or "") for x in resets]
        _rs_sh = [x for x in resets if x.get("kind") == "CEILING_SHORTENED"]
        _rs_d = dict(zip(map(id, _rs_sh), _dists(_rs_sh)))      # ★区間・液晶／実の分け方は天井の欄と同じ決まり★
        _rs_v = list(_rs_d.values())
        if not (all(_rs_v) and len(set(_rs_v)) == len(_rs_v)):
            _rs_d = {}                  # ★全部の行を見分けられないときは区別を入れない＝監査36に止めさせる★（review376 の3）
        for c in resets:
            kind = c.get("kind")
            # ★根拠の名乗り★（2026-08-24・Codexの5回目＝ここも抜けていた）
            _m = _t(c)
            if kind == "CEILING_SHORTENED":
                _lab = "設定変更後の天井"
                # ★区間と液晶／実の組で見分ける★（Codex review372 の4＝同じ区間の液晶300Gと実500Gが同じ見出しになり監査36で止まった）
                if _rs_same.count(kind) > 1 and _rs_d.get(id(c)):
                    _lab = f"{_lab}（{_rs_d[id(c)]}）"
                # ★液晶ゲーム数／実ゲーム数（2AIが2語で記録したときだけ・見出しに入っていれば重ねない）★（2026-12-09）
                _k = _counter(c)
                _ks = f"（{_k}）" if _k and _k not in _lab else ""
                body.append(f"**{_lab}**：{c['games']}G{_ks}{_m}")
            elif kind == "MORNING_STATE":
                body.append(f"**朝一の状態**：{c['state']}{_m}")
            elif kind == "ADVANTAGE_RESET":
                body.append(f"**有利区間**：{c['state']}{_m}")
        if body:
            boxes["朝一・リセット情報"] = {"title": "朝一・リセット情報",
                                          "body": body}

    # ★CZ★（2026-07-31・Codexと相談した案D）
    #   ★「全種類」だと読まれない書き方にする★
    #     どの出典も「これで全部」とは書いていないため、一覧の完全性は判定できない。
    #     表題を「CZ一覧」にせず、注意書きを**表のすぐ上**に置く（離すと読まれない）。
    czs = (material.get("czs") or {}).get("adopted") or []
    if czs:
        rows = []
        for c in czs:
            parts = []
            if c.get("games"):
                # ★値ごとに根拠を添える★（2026-08-23・Codexの指摘）
                #   表ごとに一括で名乗ると、1つでも単独確認が混ざった瞬間に
                #   ★表全体の名乗りが嘘★になる（台帳#443と同じ型）。
                parts.append(f"継続{c['games']}{_t(c, "games_basis")}")
            elif c.get("games_disputed"):
                parts.append("継続G数は出典で食い違い")
            if c.get("rate"):
                parts.append(f"期待度 {c['rate']}{_t(c, "rate_basis")}")
            elif c.get("rate_disputed"):
                parts.append("期待度は出典で書き方が異なります")
            rows.append([c["name"] + _t(c),
                         " ／ ".join(parts) if parts else "確認中"])
        boxes["確認できたCZ"] = {
            "title": "確認できたCZ", "type": "settei",
            # ★表題は中立に★（2026-08-23）＝「出典2件で確認できた」と
            #   言い切ると、DMM単独確認が1件でも混ざったとき嘘になる。
            "tables": [{"label": "確認できたCZ",
                        "headers": ["CZ", "確認できた内容"], "rows": rows,
                        "note": _cz_note(czs)}]}

    # ★どの機種にも必ずある項目は、未確認でも欄ごと出す★
    #   （2026-08-04・Codex77回目の指摘2。一部だけ埋まった箱では、
    #     載っていない項目が「未確認なのか・非該当なのか・単に省いたのか」を
    #     読者が区別できなかった）
    #   ★存在するかどうか分からない項目（上位AT・CZ等）はここに並べない★
    #     （並べると「あるのに未確認」と読めてしまう）
    # ★★基本スペックは表で出す★★（2026-09-01・運営者の指示）
    #   ★値は1文字も変えない★＝いままで本文に書いていた文字を
    #   そのままセルへ移すだけ。
    #   ★育成と再検査は、本文でも表でも同じに数える★ようにしてある
    #   （grow_machine._units / recheck.check_decision_vs_body）。
    spec_rows = [["機種名", name]]
    spec_rows.append(["登場時期", _fmt_release(release) if release
                      else PENDING_ITEM])
    # ★型式名は書かない★（2026-08-09・運営者決定。同定専用にした）
    _pr2 = payout_range_view(adopted, material.get("setting_labels_seen"))
    spec_rows.append(["機械割",
                      f"{_pr2[0]}%〜{_pr2[1]}%{_t(_pr2[2])}" if _pr2
                      else PENDING_ITEM])
    g50 = adopted.get("games_per_50")
    spec_rows.append(["50枚あたりのゲーム数",
                      f"約{g50['value']['games']:g}G{_t(g50)}" if g50
                      else PENDING_ITEM])
    boxes["基本スペック"] = {
        "title": "基本スペック", "type": "table",
        "tables": [{"headers": ["項目", "内容"], "rows": spec_rows}]}

    # 設定別の表（★集まった設定だけ★＝1〜6の連番だと決めつけない）
    tables = []
    for key, label in (("at_prob", "AT初当たり確率"), ("payout_rate", "出玉率")):
        got = adopted.get(key)
        if not got:
            continue
        # ★値ごとに根拠を名乗る★（2026-08-23・Codexの再レビューP0-2）
        #   ★ここだけ名乗りが無かった★＝spec_lookup は at_prob/payout_rate にも
        #   DMM単独の例外を当てられるので、設定別の値が
        #   **断りなしで普通の値として**読者に出る状態だった。
        _mark = _t(got)
        rows = [[f"設定{k}", f"{got['value'][k]}{_mark}"]
                for k in sorted(got["value"])]
        note = "確認が取れた設定のみ掲載しています。"
        if _mark:
            note += SINGLE_SOURCE_NOTE
        # ★値が採れていない設定があるなら、その名前を出す★
        #   （黙って省くと「これで全部」と読まれ、段数を誤って伝えることになる）
        # ★★この表の中身から決める★★（2026-08-28・本番で誤記）
        #   材料に保存された一覧は、2AIで確定した値を足す**前**のもの。
        #   6段すべて載せている表に「掲載していません」と書いていた。
        un = _missing_labels(material, got["value"], key)
        if un:
            note += ("この機種には" + "・".join(f"設定{x}" for x in un)
                     + "もありますが、値が確認できていないため掲載していません。")
        tables.append({"label": label, "headers": ["設定", label], "rows": rows,
                       "note": note})
    # ★★ボーナス確率（設定 × BIG/REG/合算）★★（2026-08-26）
    #   ★AT を持たない機種（ジャグラー等）の設定差はここに出る★
    #   ★列は採れたものだけ★＝合算が無い機種で空の列を作らない。
    #   ★セルの穴は「未確認」★＝BIG/REG から計算して埋めない（数値を作らない）。
    _bp = adopted.get("bonus_prob")
    if _bp:
        import spec_lookup as _sp_bp
        _sp_bp.validate_bonus_prob_value(_bp["value"])
        _mark = _t(_bp)
        _keys = [k for k in ("big", "reg", "total")
                 if any(k in c for c in _bp["value"].values())]
        _hdr = ["設定"] + [_sp_bp.BONUS_COLUMN_LABELS[k] for k in _keys]
        _rows = []
        for st in sorted(_bp["value"]):
            cell = _bp["value"][st]
            _rows.append([f"設定{st}"]
                         + [(f"{cell[k]}{_mark}" if k in cell else PENDING_ITEM)
                            for k in _keys])
        _note = "確認が取れた設定のみ掲載しています。"
        if _mark:
            _note += SINGLE_SOURCE_NOTE
        # ★値が採れていない設定があるなら、その名前を出す★（Codex34回目）
        #   ★黙って省くと「これで全部」と読まれ、段数を誤って伝える★
        #   （設定別の表と同じ扱いにそろえる）
        _un_bp = _missing_labels(material, _bp["value"], "bonus_prob")
        if _un_bp:
            _note += ("この機種には" + "・".join(f"設定{x}" for x in _un_bp)
                      + "もありますが、値が確認できていないため掲載していません。")
        tables.append({"label": "ボーナス確率", "headers": _hdr,
                       "rows": _rows, "note": _note})
    if tables:
        boxes["設定示唆まとめ"] = {"title": "設定示唆まとめ", "type": "settei",
                                  "tables": tables}

    # ★箱を必ず全部並べる★（確認できていない項目は「未確認」と書いておく）
    # ★★狙い目の欄はチェッカーの線から作る★★（2026-10-04・target_projection が唯一の判定）
    import target_projection as _tp
    _tf = _tp.detail_fields(machine_row or {})
    if _tf["body"]:
        boxes[_tp.SECTION_TITLE] = {"title": _tp.SECTION_TITLE, "body": list(_tf["body"])}
    # ★★「無い」と確かめた欄には、そう書く★★（2026-11-10・運営者「更新されないページ他にもないの？」）＝
    #   直す前は天井だけが「ありません」と書けて、リセットの恩恵やCZが無い機種、天井が無い機種の狙い目まで
    #   「未確認（確認でき次第掲載します）」と約束し続けた（確認される日は来ない）。
    #   ★2AIが独立2出典で「無い」と記録したとき（reset_state / cz_state = NONE）だけ★。中身が採れていればそちらが勝つ。
    #   ★狙い目は天井が無いと確定した機種だけ★（線が出ていれば線の文が勝つ）。型から推論しない。
    def _state(k):
        return (((material.get("adopted") or {}).get(k) or {}).get("value") or {}).get("state")
    if "朝一・リセット情報" not in boxes and _state("reset_state") == "NONE":
        boxes["朝一・リセット情報"] = {"title": "朝一・リセット情報", "body": [RESET_NONE_TEXT]}
    if "確認できたCZ" not in boxes and _state("cz_state") == "NONE":
        boxes["確認できたCZ"] = {"title": "確認できたCZ", "body": [CZ_NONE_TEXT]}
    if _tp.SECTION_TITLE not in boxes and _cs_v == "NONE":
        boxes[_tp.SECTION_TITLE] = {"title": _tp.SECTION_TITLE, "body": [TARGET_NONE_TEXT]}
    sections = []
    for title in SECTION_ORDER:
        sections.append(boxes.get(title)
                        or {"title": title, "body": [PENDING_TEXT]})
    # ★★モード・ゾーンは、控えがあるときだけ差し込む★★（2026-09-02）
    #   ★未確認なら欄ごと出さない★（運営者の判断）ので、
    #   控えが無ければ何も足さない＝いまの記事は1文字も変わらない。
    _mz = mode_box_for(slug, (material or {}).get("mode_corpus"))
    if _mz:
        _pos = next((p for ti, p in OPTIONAL_SECTIONS if ti == MODE_TITLE), 2)
        sections = sections[:_pos] + [_mz] + sections[_pos:]
    # ★噂の箱は中身ができてから★（2026-08-12・運営者決定）
    #   新台の時点では噂も小ネタも無いので、箱ごと出さない。
    return {
        "slug": slug,
        "updated": date.today().isoformat(),
        # ★導入月が分からないなら「登場予定です」と書かない★（Codex指摘5）
        "lead": (LEAD_TEMPLATE.format(name=name,
                                      release=_fmt_release(release))
                 if release else LEAD_NO_DATE.format(name=name)),
        "summaryBoxes": list(_tf["summaryBoxes"]),
        "factTable": facts,
        "sections": sections,
        **({_tp.KEY: _tf["projection"]} if _tf["projection"] else {}),
    }


# ★★本番の入口は machine_row を必ず渡す★★（2026-10-04・Codex review221 の13）
#   渡し忘れると、その入口からの記事だけ狙い目が永久に「未確認」のまま（気づけない）。
MACHINE_ROW_WIRING = (
    ("scripts/add_machine_run.py", "run_one"),
    ("scripts/publish_new_machine.py", "publish_from_material"),
    ("scripts/grow_machine.py", "plan_one"),
    ("scripts/build_new_article.py", "main"),
)


def machine_row_wiring_problems(base: str | None = None) -> list:
    """本番の入口4か所の build_detail 呼び出しに machine_row= があるか（ast で見る）。"""
    import ast
    root = base or BASE
    ng = []
    for rel, fn in MACHINE_ROW_WIRING:
        try:
            tree = ast.parse(open(os.path.join(root, rel), encoding="utf-8").read())
        except Exception as e:            # noqa: BLE001
            ng.append(f"{rel}: 読めません: {e}")
            continue
        found = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == fn:
                for c in ast.walk(node):
                    if isinstance(c, ast.Call) and (
                            getattr(c.func, "attr", None) == "build_detail"
                            or getattr(c.func, "id", None) == "build_detail"):
                        found += 1
                        if not any(k.arg == "machine_row" for k in c.keywords):
                            ng.append(f"{rel}:{c.lineno} {fn} の build_detail に machine_row がありません")
        if not found:
            ng.append(f"{rel}: {fn} の中に build_detail の呼び出しが見つかりません")
    return ng


def can_publish_page(slug: str):
    """★ページを作れる見込みがあるか★（2026-07-31・実際の危険を確認して追加）

    `index.html` は machines.json の全機種に `/machines/{slug}/` へリンクを張る。
    データだけ書いてページを作らないと、**本番に404リンクができる**。

    いまの作りでは新台のページを作る経路が無い:
      - 通常経路は「公開用のHTMLはここからは作れません」と拒否
      - `--legacy` は既存ページの修理専用で、無い slug は拒否
    そこで**ページを作れないならデータも書かない**（片方だけ残さない）。
    """
    page = os.path.join(BASE, "machines", slug, "index.html")
    if os.path.isfile(page):
        return None
    return ("ページを作る経路がありません。データだけ書くと、"
            "トップページから404になるリンクができます"
            "（machines/{s}/index.html が要ります）".format(s=slug))


def apply(slug, machine, detail, allow_no_page: bool = False) -> list:
    """書き込む。★既にある機種は絶対に上書きしない★"""
    if not allow_no_page:
        why = can_publish_page(slug)
        if why:
            raise BuildError(why)
    rows = _sj.read_rows(MACHINES)
    if any(m.get("slug") == slug for m in rows):
        raise BuildError(f"{slug} はすでに machines.json にあります（上書きしません）")
    dp = os.path.join(DETAILS, f"{slug}.json")
    if os.path.isfile(dp):
        raise BuildError(f"{dp} がすでにあります（上書きしません）")
    # ★2つのファイルを「そろって」書く★（Codex指摘6・自分で確認）
    #   以前は machines.json を先に書き、そのあと記事を書いていた。
    #   後者で失敗すると**一覧にだけ機種がある**中途半端な状態が残る。
    #   いったん別名で書き、両方そろってから置き換える。
    #   片方の置き換えで失敗したら、もう片方を元に戻す。
    rows.append(machine)
    tmp_m, tmp_d = MACHINES + ".new", dp + ".new"
    backup = None
    try:
        for path, data in ((tmp_m, rows), (tmp_d, detail)):
            with open(path, "w", encoding="utf-8", newline=chr(10)) as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
                f.write(chr(10))
        backup = MACHINES + ".bak"
        os.replace(MACHINES, backup)
        try:
            os.replace(tmp_m, MACHINES)
            os.replace(tmp_d, dp)
        except Exception:
            os.replace(backup, MACHINES)      # ★元に戻す★
            backup = None
            raise
    finally:
        for t in (tmp_m, tmp_d):
            if os.path.exists(t):
                os.remove(t)
        if backup and os.path.exists(backup):
            os.remove(backup)
    return [MACHINES, dp]


# ---------------------------------------------------------------- selftest

def selftest() -> int:
    results = []
    nl = chr(10)

    def t(name, cond):
        results.append((name, bool(cond)))
        print(("✅" if cond else "❌") + " " + name)

    t("★★何を数えるかの文は、整えた形で書き、空白だけなら書かない★★（2026-10-02）",
      counted_phrase({"counted": " ＣＺ間 "}) == "（CZ間を数えます）"
      and counted_phrase({"counted": "   "}) == ""
      and counted_phrase({}) == "")
    # ★★液晶ゲーム数／実ゲーム数★★（2026-12-09・運営者「はっきり分けるようにしてね」）
    t("★★2AIが2語で記録した但し書きは「（AT間の液晶ゲーム数を数えます）」と出す★★",
      counted_phrase({"_from": "confirmed_values", "counted": "AT間", "count_note": "液晶ゲーム数"}) == "（AT間の液晶ゲーム数を数えます）"
      and counted_phrase({"_from": "confirmed_values", "count_note": "実ゲーム数"}) == "（実ゲーム数を数えます）")
    t("★★機械の行（2AIの控えでない）は、括弧がたまたま2語でも描かない★★（Codex review372 の3）",
      counted_phrase({"counted": "AT間", "count_note": "液晶ゲーム数"}) == "（AT間を数えます）")
    t("★機械の読み取りの書き方（「液晶G数」）は出さない★（いまある記事の行は変わらない）",
      counted_phrase({"counted": "通常時", "count_note": "液晶G数"}) == "（通常時を数えます）")
    _cl2 = [{"_from": "confirmed_values", "kind": "GAME", "counted": "通常時", "count_note": "液晶ゲーム数"},
            {"_from": "confirmed_values", "kind": "GAME", "counted": "通常時", "count_note": "実ゲーム数"}]
    t("★★区間が同じでも、液晶と実の2つの天井は見出しで見分ける★★",
      ceiling_labels(_cl2) == ["ゲーム数天井（通常時・液晶ゲーム数）", "ゲーム数天井（通常時・実ゲーム数）"])
    _cl4 = [{"kind": "GAME", "counted": "AT間"},
            {"_from": "confirmed_values", "kind": "GAME", "counted": "AT間", "count_note": "実ゲーム数"}]
    t("★★同じ区間で片方の液晶／実が分からないときは見出しを分けない★★（Codex review374 の2＝重複の検査に止めさせる）",
      len(set(ceiling_labels(_cl4))) == 1)
    _cl5 = [{"kind": "GAME", "counted": "CZ間"},
            {"_from": "confirmed_values", "kind": "GAME", "counted": "AT間", "count_note": "実ゲーム数"}]
    t("　（対照）区間が違えば、片方だけ語があっても今までどおり区間で分ける",
      ceiling_labels(_cl5) == ["ゲーム数天井（CZ間）", "ゲーム数天井（AT間・実ゲーム数）"])
    _cl6 = [{"_from": "confirmed_values", "kind": "GAME", "counted": "AT間", "count_note": "液晶ゲーム数"},
            {"_from": "confirmed_values", "kind": "GAME", "count_note": "液晶ゲーム数"}]
    t("★★区間のある行と無い行が混ざるときは、液晶／実で見出しを分けない★★（review375 の4＝監査36に止めさせる）",
      len(set(ceiling_labels(_cl6))) == 1)
    _cl7 = [{"_from": "confirmed_values", "kind": "GAME", "count_note": "液晶ゲーム数"},
            {"_from": "confirmed_values", "kind": "GAME", "count_note": "実ゲーム数"}]
    t("　（対照）どちらも区間なしで液晶と実なら見出しで分ける",
      ceiling_labels(_cl7) == ["ゲーム数天井（液晶ゲーム数）", "ゲーム数天井（実ゲーム数）"])
    _cl3 = [{"kind": "GAME", "counted": "AT間"}, {"kind": "GAME", "counted": "CZ間"}]
    t("　（対照）但し書きが無い機種の見出しは今までのまま",
      ceiling_labels(_cl3) == ["ゲーム数天井（AT間）", "ゲーム数天井（CZ間）"])

    def _old_wording_article():
        """表の箱に古い文言だけが入っている記事（ssb1・prskkm と同じ形）。"""
        return {"slug": "zzz", "sections": [
            {"title": ti,
             "body": [PENDING_TEXT_OLD if ti in TABLE_SECTIONS else "本文です。"]}
            for ti in SECTION_ORDER]}

    def raises(fn, word=""):
        try:
            fn()
            return False
        except BuildError as e:
            return (word in str(e)) if word else True
        except Exception:
            return False

    t("★slugは公式URLの末尾から作る（名前から作らない）★",
      slug_from_url("https://www.s-bellco.co.jp/products/slot/lbinko/") == "lbinko")
    t("　slugにできない形は拒否する",
      raises(lambda: slug_from_url("https://x.example/products/slot/%%%/")))

    # ★実物の抽出器は採用値に必ず根拠を入れる★（2026-08-23）
    #   ★根拠の無い値は「検索の濃さに数えない」側に落ちる★ので、
    #   試験の材料も実物と同じ形にしておく（手で作った形で通さない）。
    IM = {"basis": "INDEPENDENT_MULTI"}
    MAT = {"adopted": {
        "model_code": {**IM, "value": "Lびん娘NY1", "sources": ["a", "b"]},
        "payout_range": {**IM,
                         "value": {"low": 97.3, "high": 112.5, "unit": "%"},
                         "sources": ["a", "b"]},
        "payout_rate": {**IM, "value": {"1": "97.3%", "6": "112.5%"},
                        "sources": ["a", "b"]},
    }}
    m = build_machine("lbinko", "Lすーぱぁびん娘", "bellco",
                      "https://www.s-bellco.co.jp/products/slot/lbinko/", "2026-08", MAT)
    t("★★新台は判定書つき（statusを書かない・旧契約と同居しない）★★"
      "（2026-08-04・Codex71〜72回目）",
      "status" not in m
      and m["publication_policy"] == _pd.EMIT_SCHEMA
      and m["publication_policy"] == m["page_decision"]["schema_version"]
      and _pd.machine_class(m) in ("AUTO_INDEXABLE", "AUTO_PENDING"))
    def _ledger(_slug_unused, field_values, extra=None):
        # ★slugは登録関数が公式URLから引く★（試験が名乗らない＝本番と同じ）
        """控えに実在させる。★本物の登録関数を通す★（2026-08-24・Codexの6回目）

        ★直す前は控えのJSONを手で書いていた★＝
          出典の実在照合も、判断者も、値と引用の突き合わせも通っていなかった。
          ＝「試験が実際の登録関数を通さず、都合のよいJSONを直接作る」型。
        ★ここでは通信だけを差し替える★（`fetch` を渡す）。
          それ以外は本番とまったく同じ道を通る。
        """
        # ★★置き場ごと一時の場所へ向ける★★（本番の道をそのまま通すため）
        #   `record()` は公式URLから機種名を**正本から引く**ので、
        #   待ち行列も同じ置き場に用意する。
        #   ★本物の書類フォルダには一切触らない★
        import local_paths as _lp_t
        _d = _tf_t.mkdtemp(prefix="cv_")
        _lp_real = _lp_t.DOCS
        _lp_t.DOCS = _d
        _cv_t.STORE = os.path.join(_d, "confirmed_values.json")
        if not os.path.exists(_cv_t.STORE):
            _cv_t.init_store()   # ★初回は明示的に作る★
        _url = "https://p-town.dmm.com/machines/dmm_1/pw_x/"
        # ★★待ち行列は本物の登録関数で作る★★（2026-08-27・台帳#485）
        #   ★直す前は手書きのJSONで「鍵＝公式URL」と置いていた★＝
        #   それは**まさに壊れていた形**で、試験の材料がバグを写していた。
        #   本物の add/save を通せば、形が変わっても試験が付いてくる。
        import pending_machines as _pm_t
        _pm_real = _pm_t.STORE
        _pm_t.STORE = os.path.join(_d, "add_machine_pending.json")
        _q_t = _pm_t._empty()
        _pm_t.add(_q_t, "L試験機", _url, "m", "2026-09",
                  source_machine_id="dmm_1_pw_x")
        _pm_t.save(_q_t)

        def _fake_fetch(url, _quotes=None):
            # ★そのページに引用が実在する★状態を作る（通信だけの代役）
            body = " ".join(_quotes or [])
            return ("<html><head><title>L試験機 スペック</title></head>"
                    f"<body><h1>L試験機</h1><p>{body}</p></body></html>")

        def _put(field, value, quote):
            """★引用は呼ぶ側が固定の文で渡す★（2026-08-24・Codexの7回目）

            ★直す前は `check_shape()` の戻り値から引用を作っていた★＝
              照合すべき値が誤って空になっても、引用側も空になるので
              **試験は緑のまま**（実際に純増でそうなっていた）。
            ★出典も `parse_source("URL|引用")` から作る★＝
              発行者を自己申告せず、URLから引かせる（本番と同じ道）。
            """
            _cv_t.record(
                "", field, value,
                [_cv_t.parse_source(
                    "https://p-town.dmm.com/machines/dmm_1|" + quote),
                 _cv_t.parse_source(
                    "https://chonborista.com/slot/dmm_1|" + quote)],
                ["claude", "codex"],
                "2AIで出典2件を突き合わせ、同じ値であることを確かめました",
                official_url=_url,
                fetch=lambda u, q=(quote,): _fake_fetch(u, q))

        # ★固定の引用★（検査対象から作らない。値がここに書いてある）
        _QUOTES = {
            "ceilings_complete": "L試験機の解析 天井は YES 全部そろいました。",
            "at_net_unmapped": "L試験機の解析 純増は 3.1 と 7.4 の2種類です。",
        }

        def _flow_quote(f):
            got = [f.get("when"), f.get("trigger"), f.get("leads_to")]
            got += list(f.get("gains") or [])
            return ("L試験機の解析 " + " ".join(str(x) for x in got if x)
                    + " と確認できました。")

        try:
            for _k, _v in (extra or {}).items():
                _put(_k, _v, _QUOTES[_k])
            for _i, _v in enumerate(field_values):
                _put("gameplay" if _i == 0 else f"gameplay#{_i + 1}", _v,
                     _flow_quote(_v))
        finally:
            _lp_t.DOCS = _lp_real      # ★本物の置き場へ必ず戻す★
            _pm_t.STORE = _pm_real     # ★待ち行列の置き場も必ず戻す★

    def _gp_mat(flows=None, unmapped=None):
        m = {"adopted": {}, "ceilings": {"adopted": []},
             "at_specs": {"adopted": []}, "czs": {"adopted": []},
             "resets": {"adopted": []}}
        if flows:
            # ★★本物の取り込みに作らせる★★（2026-08-24・Codexの5回目）
            #   ★直す前は印を手で付けていた★＝本番では
            #   `confirmed_values.merge_into` が入れるので、
            #   **その処理が刻む印（項目名など）を試験が知らないまま**だった。
            #   ＝「都合のよいJSONを直接作る試験」。
            #   ここでは控えを先に用意し、本番と同じ関数に入れさせる。
            _ledger("pw_x", flows)
            _cv_t.merge_into(m, "pw_x")
        if unmapped:
            # ★★本物の取り込みに作らせる★★（2026-08-24・Codexの5回目）
            #   ★手で印を付けていた★＝本番が刻む項目名を知らないまま
            #   試験していたので、照合の抜けに気づけなかった。
            _ledger("pw_x", [], extra={"at_net_unmapped": {
                "values": unmapped, "mapping": "UNCONFIRMED"}})
            _cv_t.merge_into(m, "pw_x")
        return m

    # ★★控えを実際に作って、本番と同じ読み口で照合させる★★
    #   （2026-08-24・Codexの4回目の指摘＝2AIの印が自己申告だった）
    #   ★印だけの手作りで試験すると、照合を外しても気づけない★ので、
    #   本物の置き場（一時ディレクトリ）へ控えを書いてから記事を作る。
    import tempfile as _tf_t

    import confirmed_values as _cv_t
    _cv_t.STORE = os.path.join(_tf_t.mkdtemp(prefix="cv_"),
                               "confirmed_values.json")

    def _raises(fn) -> bool:
        """★その呼び出しが例外で止まるか★（止まらなければ守りが無い）"""
        try:
            fn()
        except Exception:                                    # noqa: BLE001
            return True
        return False


    def _gp_body(mat):
        d = build_detail("pw_x", "試験機", "2026-09-07", mat)
        got = next((x for x in d["sections"] if x["title"] == "ゲーム性"), None)
        return (got or {}).get("body") or []

    t("★★確定値が無ければ、ゲーム性は未確認のまま★★（台帳#344）",
      _gp_body(_gp_mat()) == [PENDING_TEXT])
    _f1 = [{"when": "通常時", "trigger": "周期抽選", "leads_to": "CZ"}]
    _ledger("pw_x", _f1)
    t("★★2AIが構造で記録した流れを、定型文にして書く★★（台帳#344）",
      _gp_body(_gp_mat(_f1))
      == ["通常時は**周期抽選**から**CZ**へ進む流れがあります"])
    t("★★古い結び（言い切り）の行は、いまの結びの行に直る／ほかの文は触らない★★"
      "（2026-10-15）",
      upgrade_gameplay_line("通常時は**周期抽選**から**CZ**へ進みます")
      == "通常時は**周期抽選**から**CZ**へ進む流れがあります"
      and upgrade_gameplay_line("突破するとメインATへ進みます。")
      == "突破するとメインATへ進みます。"
      and upgrade_gameplay_line("CZ成功後は**メインAT**へ進みます。")
      == "CZ成功後は**メインAT**へ進みます。"
      and upgrade_gameplay_line("**A**から**B**へ進む流れがあります")
      == "**A**から**B**へ進む流れがあります")
    # ★★対照実験★★＝本物の取り込みで作った材料でも、
    #   そのあと控えから消えていれば公開を断る（＝印だけでは通らない）
    _mat_signed = _gp_mat(_f1)          # 本物の取り込みが印を刻んだ材料
    _ledger("pw_x", [])                 # 控えを空にする
    t("★★控えに無い値は、2AIの印が付いていても公開を断る★★"
      "／★印は材料の中の文字列なので、誰でも付けられる★",
      _raises(lambda: build_detail("pw_x", "試験機", "2026-09-07",
                                   _mat_signed)))
    _ledger("pw_x", _f1)
    # ★★項目名まで見ている★★（別項目の控えを証明に使えない）
    _mat_wrong = json.loads(json.dumps(_mat_signed))
    for _r in _mat_wrong["gameplays"]["adopted"]:
        _r["_field"] = "cz"             # 実在するが、この値の項目ではない
    # ★★関所そのものを直接試す★★（2026-08-24）
    #   ★これが無いと、名簿から箱を外しても試験が緑のままだった★＝
    #   表示の道が別に名乗りを求めるので、**関所を外した影響が見えなかった**。
    #   ＝守りが二重にあるとき、片方を消しても気づけない。
    # ★★試験の側で「あるべき箱」を書き留める★★（2026-08-24）
    #   ★直す前は名簿そのものを回していた★＝名簿から箱を減らすと
    #   **試験のケースも一緒に減って、緑のまま**だった。
    #   ＝壊す対象からケースを作る試験は、その対象を壊しても気づけない。
    _MUST_GATE = ("adopted", "ceilings", "at_specs", "czs", "gameplays",
                  "resets")
    t("★★読者に出る箱が、名簿から漏れていない★★"
      "（箱を減らしたら、ここで落ちる）",
      set(_MUST_GATE) <= set(_pd.READER_BOXES))
    for _box in _MUST_GATE:
        if _box == "adopted":
            _bare = {"adopted": {"payout_range": {"value": {"low": 97,
                                                            "high": 110}}}}
        else:
            _bare = {"adopted": {}, _box: {"adopted": [{"name": "x",
                                                        "kind": "GAME",
                                                        "amount": 999,
                                                        "unit": "G",
                                                        "when": "通常時",
                                                        "trigger": "a",
                                                        "leads_to": "b",
                                                        "state": "高確",
                                                        "mode": "MAIN_AT",
                                                        "net": 2.0}]}}
        t(f"★★関所は {_box} の根拠なしを断る★★"
          "（名簿から外したら、ここが落ちる）",
          _raises(lambda m=_bare: require_basis(m, "zzz")))

    # ★★外側に別の表示値を足した形は通さない★★（2026-08-24・Codexの6回目）
    #   ★控えの正しい値を内側に置いたまま、外に嘘の値を足せた★＝
    #   照合は内側だけを見て通り、記事は外側を出す（読者への誤情報経路）。
    _mat_extra = json.loads(json.dumps(_mat_signed))
    for _r in _mat_extra["gameplays"]["adopted"]:
        # ★控えとまったく同じ形を内側に置く★
        #   ★除外は _core と同じにする★（2026-08-29）＝
        #   basis を含めると控えと一致しなくなり、
        #   ★この試験が「外側に足した」ではなく「形が違う」で通ってしまう★
        #   （壊し方の道具に「守られていません」と名指しされて気づいた）。
        _r["value"] = _core(_r)
        _r["leads_to"] = "嘘の行き先"
    t("★★内側が控えと一致していても、外側に別の値があれば断る★★"
      "／★控えは正しいまま、記事だけ嘘になる経路★",
      _raises(lambda: build_detail("pw_x", "試験機", "2026-09-07",
                                   _mat_extra)))

    # ★★控えを通らない書き込み口が残っていない★★（2026-08-24・Codexの8回目）
    #   ★字面で見るのをやめた★＝同じ語が2か所にあると、
    #   片方を書き換えても試験が緑のままだった（実際にそうなった）。
    #   ★実際に動かして、書けないことを確かめる★
    import contextlib as _ctx8
    import io as _io8
    _argv8 = sys.argv[:]
    _slug8 = "zzz_cli_probe"
    _det8 = os.path.join(BASE, "assets", "data", "machine-details",
                         f"{_slug8}.json")
    #   ★「例外で落ちた」を「止まった」と数えない★＝
    #     書き込み関数が別の理由で失敗しても、口が開いていることに変わりはない。
    #     ★実際に呼ばれたかどうかを見る★
    _called8 = []
    _real_apply8 = globals()["apply"]

    def _spy8(*a, **k):
        _called8.append(a)
        return []

    try:
        globals()["apply"] = _spy8
        #   ★★導入日を必ず渡す★★（2026-08-29・自分で踏んだ罠⑫）
        #     ★手前に「導入日が無ければ作らない」を足したので、
        #       渡さないと build_machine がそこで例外になり、
        #       **この試験が見たい奥の守りを一度も通らなくなった**★
        #       ＝壊し方の道具が「守られていません」と正しく赤くした。
        sys.argv = ["build_new_article.py", "--apply",
                    "--name", "L試験機",
                    "--maker", "bellco",
                    "--release", "2026-09-07",
                    "--official-url",
                    f"https://m.example/products/slot/{_slug8}/"]
        with _ctx8.redirect_stdout(_io8.StringIO()):
            try:
                _rc8 = main()
            except SystemExit as e:                          # noqa: BLE001
                _rc8 = e.code if isinstance(e.code, int) else 1
            except Exception:                                # noqa: BLE001
                _rc8 = 1
    finally:
        globals()["apply"] = _real_apply8
        sys.argv = _argv8
    t("★★手作業の口からは公開できない★★"
      "／★無人の経路だけ塞いでも、手元の口が開いていれば同じこと★",
      not _called8 and _rc8 != 0 and not os.path.isfile(_det8))

    t("★★別の項目の控えでは通らない★★"
      "／★値だけを照合すると、出玉率の控えでAT確率を通せてしまう★",
      _raises(lambda: build_detail("pw_x", "試験機", "2026-09-07",
                                   _mat_wrong)))
    _f2 = [{"trigger": "全国制覇", "leads_to": "上位CZ",
            "gains": ["上乗せ", "武将参戦"]}]
    _ledger("pw_x", _f2)
    t("　条件が無い流れは「〜は」を付けずに書く／結果があれば添える",
      _gp_body(_gp_mat(_f2))
      == ["**全国制覇**から**上位CZ**へ進む流れがあります（上乗せ・武将参戦を獲得）"])
    t("★★AT名と対応の付かない純増は、必ず断りを添えて書く★★"
      "（順に並べると読者が対応を推測してしまう）",
      _gp_body(_gp_mat(unmapped=["3.1", "7.4"]))
      == ["**AT純増（AT名との対応は未確認）**：約3.1枚/G、約7.4枚/G"])
    t("★★ゲームの流れは公開ゲートのclaimに数えない★★"
      "（記事には出すが、検索に載せる判定は変えない）",
      (lambda: __import__("page_decision").claims_from_material(
          _gp_mat([{"trigger": "全国制覇", "leads_to": "上位CZ"}],
                  unmapped=["3.1"])) == [])())
    # ★★v2：型が決まっていなければ載せない★★（2026-08-25）
    #   ★黙って AT の線に倒さない★＝原因が隠れるため（Codexの助言）
    # ★v2の発行は止めているので、判定を直接呼んで確かめる★（2026-08-26）
    t("★★型が決まっていない材料は indexable にならない★★"
      "／★AT の線に黙って倒すと、原因が見えなくなる★",
      _pd.decide_v2(MAT)["indexable"] is False
      and "MACHINE_PROFILE_UNKNOWN" in _pd.decide_v2(MAT)["reason_codes"])
    # ★★AT型と分かっていて、固有ゲーム性が無ければ載せない★★（従来の線）
    _m_at = build_machine("lbinko", "Lすーぱぁびん娘", "bellco",
                          "https://www.s-bellco.co.jp/products/slot/lbinko/",
                          "2026-08",
                          {**MAT, "adopted": {
                              **(MAT.get("adopted") or {}),
                              "machine_profile": {
                                  **IM, "value": {"profile": "AT_CZ"},
                                  "sources": ["a", "b"]}}})
    t("★★AT型なのに固有ゲーム性が無ければ載せない★★（従来の線は維持）",
      _pd.machine_class(_m_at) == "AUTO_PENDING"
      and "NO_UNIQUE_GAMEPLAY" in _m_at["page_decision"]["reason_codes"])
    # ★★ノーマル機は、ボーナス確率があれば載る★★（★今回の欠陥の解消★）
    _m_bonus = build_machine("zzz_norm", "試験ノーマル機", "bellco",
                             "https://www.s-bellco.co.jp/products/slot/x/",
                             "2026-08",
                             {"adopted": {
                                 "machine_profile": {
                                     **IM, "value": {"profile": "BONUS"},
                                     "sources": ["a", "b"]},
                                 "ceiling_state": {
                                     **IM, "value": {"state": "NONE"},
                                     "sources": ["a", "b"]},
                                 "bonus_prob": {
                                     **IM, "value": {"1": {"big": "1/300", "reg": "1/450"},
                          "6": {"big": "1/240", "reg": "1/360"}},
                                     "sources": ["a", "b"]},
                                 "payout_range": {
                                     **IM, "value": {"low": 97.0, "high": 110.0,
                                                     "unit": "%"},
                                     "sources": ["a", "b"]},
                                 "games_per_50": {
                                     **IM, "value": {"games": 36.1},
                                     "sources": ["a", "b"]}}})
    # ★★v2の発行はまだ止めている★★（2026-08-26・Codexの28回目）
    #   画面側と公開物の生成が v1 しか知らないため。
    #   ★判定の仕組みは入っている★ので、ここでは v2 を直接呼んで確かめる。
    #   ★配線がそろったら、build_machine が v2 を出すように戻す★
    _mat_bonus = {"adopted": {
        "machine_profile": {**IM, "value": {"profile": "BONUS"},
                            "sources": ["a", "b"]},
        "ceiling_state": {**IM, "value": {"state": "NONE"},
                          "sources": ["a", "b"]},
        "bonus_prob": {**IM, "value": {"1": {"big": "1/300", "reg": "1/450"},
                          "6": {"big": "1/240", "reg": "1/360"}},
                       "sources": ["a", "b"]},
        "payout_range": {**IM, "value": {"low": 97.0, "high": 110.0,
                                         "unit": "%"}, "sources": ["a", "b"]},
        "games_per_50": {**IM, "value": {"games": 36.1},
                         "sources": ["a", "b"]}}}
    _dec_bonus = _pd.decide_v2(_mat_bonus)
    t("★★★ノーマル機も検索に載せられる★★★"
      "／★直す前は at:/cz: が必須で、原理的に永久に載らなかった★",
      _dec_bonus["indexable"] is True)
    t("　ノーマル機の判定書に、型と天井の状態が残る",
      _dec_bonus["machine_profile"] == "BONUS"
      and _dec_bonus["ceiling_state"] == "NONE")
    # ★★「無い」と確かめた欄には、そう書く★★（2026-11-10＝直す前は「確認でき次第掲載します」と約束し続けた）
    _none_mat = {"adopted": {
        "ceiling_state": {**IM, "value": {"state": "NONE"}, "sources": ["a", "b"]},
        "reset_state": {**IM, "value": {"state": "NONE"}, "sources": ["a", "b"]},
        "cz_state": {**IM, "value": {"state": "NONE"}, "sources": ["a", "b"]}}}
    _nd = {s["title"]: s for s in build_detail("zzz_n", "試験機N", "2026-11-02", _none_mat,
                                               machine_row={})["sections"]}
    t("★★リセットの恩恵が無いと確かめたら、朝一・リセットの欄にそう書く★★",
      _nd["朝一・リセット情報"]["body"] == [RESET_NONE_TEXT])
    t("★★CZが無いと確かめたら、CZの欄にそう書く（表の箱でも通る）★★",
      _nd["確認できたCZ"]["body"] == [CZ_NONE_TEXT]
      and not article_contract_problems({"slug": "zzz_n", "sections": list(_nd.values())}))
    t("★★天井が無いと確かめたら、狙い目の欄にそう書く★★",
      _nd["当サイトの狙い目"]["body"] == [TARGET_NONE_TEXT])
    # ★★大手と比べて2AIが足した欄は、新台の記事の契約でも在るときだけ数える★★（2026-11-10・add_items）
    import tempfile as _tfa
    global ADDED_SECTIONS
    _keep_added = ADDED_SECTIONS
    _ad = os.path.join(_tfa.mkdtemp(prefix="added_"), "a.json")
    try:
        with open(_ad, "w", encoding="utf-8") as _f:
            json.dump({"zzz_ad": ["有利区間"]}, _f, ensure_ascii=False)
        ADDED_SECTIONS = _ad
        _base_t = expected_titles({"slug": "zzz_ad", "sections": []})
        _det_t = {"slug": "zzz_ad", "sections": [{"title": x} for x in _base_t] + [{"title": "有利区間"}]}
        _det_o = {"slug": "zzz_other", "sections": _det_t["sections"]}
        t("★★足した欄（added-sections.json に載った名前）は、記事の決まった欄の並びに数える★★",
          expected_titles(_det_t) == _base_t + ["有利区間"]
          and expected_titles(_det_o) == _base_t)
        with open(_ad, "w", encoding="utf-8") as _f:
            _f.write('{"zzz_ad": "有利区間"}')
        try:
            expected_titles(_det_t)
            _broken_ok = False
        except BuildError:
            _broken_ok = True
        t("　一覧が壊れていたら例外（黙って「足した欄なし」と読まない）", _broken_ok)
    finally:
        ADDED_SECTIONS = _keep_added
    # ★★検索向けの題名は、載っている中身だけを名乗る★★（2026-11-10）
    t("★★題名＝狙い目が出ていれば「天井・狙い目」／天井だけなら「天井・スペック」／どちらも無ければ「スペック・基本情報」★★",
      seo_title("機X", True, True) == "機X 天井・狙い目"
      and seo_title("機X", True, False) == "機X 天井・スペック"
      and seo_title("機X", False, False) == "機X スペック・基本情報")
    _part_mat = {"adopted": {"cz_state": {**IM, "value": {"state": "PRESENT"}, "sources": ["a", "b"]}}}
    _pdd = {s["title"]: s for s in build_detail("zzz_n", "試験機N", "2026-11-02", _part_mat,
                                                machine_row={})["sections"]}
    t("　（対照）「ある」と記録しただけなら、未確認のまま（中身が採れたら中身を出す）",
      is_pending_body(_pdd["確認できたCZ"]["body"]) and is_pending_body(_pdd["当サイトの狙い目"]["body"]))
    t("　CZの箱で「無い」の決まり文句以外の文だけなら、今までどおり表を求める",
      bool(article_contract_problems({"slug": "zzz_n", "sections": [
          {"title": "確認できたCZ", "body": ["CZは無いと思います。"]}]})))
    # ★★単独確認の値には、どこに出ても必ず名乗りが付く★★
    #   （2026-08-23・Codexの敵対的レビュー指摘4）
    #   ★私はCZの表しか直しておらず★、機械割・50枚あたり・天井・AT・
    #   factTable には**断りなしで単独確認の値が出る**状態だった。
    #   ＝台帳#443（sf6・確かめていない「2件で一致」の名乗り）と同じ型。
    SS = {"basis": "SINGLE_NEAR_RELEASE"}
    MAT_SS = {"adopted": {
        "payout_range": {**SS, "value": {"low": 97.0, "high": 110.0,
                                         "unit": "%"}, "sources": ["a"]},
        "games_per_50": {**SS, "value": {"games": 36.1}, "sources": ["a"]},
        # ★設定別の表も入れる★（Codexの指摘＝前回の材料に無かったので
        #   名乗りの抜けを検出できなかった）
        "payout_rate": {**SS, "value": {"1": "97.0%", "6": "110.0%"},
                        "sources": ["a"]}},
        "ceilings": {"adopted": [{**SS, "kind": "GAME", "amount": 999,
                                  "unit": "G", "benefit": "AT当選",
                                  "sources": ["a"]}]},
        "at_specs": {"adopted": [{**SS, "mode": "MAIN_AT", "net": 1.0,
                                  "sources": ["a"]}]},
        "czs": {"adopted": [{**SS, "name": "試験CZ", "games": "8G",
                             "games_basis": SS["basis"], "sources": ["a"]}]}}
    _d_ss = build_detail("zzz", "試験機", "2026-08-17", MAT_SS)

    def _all_text(d):
        out = []
        for sec in (d.get("sections") or []):
            out += [str(x) for x in (sec.get("body") or [])]
            for tb in (sec.get("tables") or []):
                out.append(str(tb.get("note") or ""))
                for row in (tb.get("rows") or []):
                    out += [str(x) for x in (row or [])]
        for row in (d.get("factTable") or []):
            out += [str(x) for x in (row or [])]
        return out

    _texts = _all_text(_d_ss)
    _NUM_MARKS = ("97.0%", "36.1G", "999G", "約1.0枚", "8G", "110.0%")
    # ★名乗りの文言は正本から取る★（2026-08-26。文言を変えても試験が追随する）
    # ★★2026-10-14・運営者の判断「印を消して数値だけ出す」★★
    #   ＝裏付けの弱い値にも、読者向けの名乗り・断り書きを付けない（よそを見ていると読めるため）。
    #   ★値そのものは今までどおり出る★（根拠の区分は内部に残り、検索の濃さには数えない）。
    _shown = [m for m in _NUM_MARKS if any(m in x for x in _texts)]
    _told = [x for x in _texts if "確認1件" in x or "1件のみ" in x or "裏付け" in x]
    t("★★裏付けの弱い値も、読者向けの名乗り・断り書きを付けない★★"
      "（★「確認1件」はよそを見ていると読める＝運営者の判断 2026-10-14★）",
      _texts and len(_shown) >= 4 and not _told
      and all(v == "" for v in BASIS_SUFFIX.values()) and SINGLE_SOURCE_NOTE == "")
    if _told:
        print("   ★名乗りが残っている箇所★: " + " / ".join(_told[:3]))
    t("　根拠の分からない値は、今までどおり公開を断る（名乗りを消しても区分の検査は残す）",
      _raises(lambda: _basis_tag("UNKNOWN_BASIS")))

    MAT_FULL = dict(MAT)
    MAT_FULL["at_specs"] = {"adopted": [
        {**IM, "mode": "MAIN_AT", "games": 30, "net": 2.8,
         "sources": ["a", "b"]}]}
    # ★v2：型を記録していないと載らない★（2026-08-25）
    MAT_FULL["adopted"] = {**(MAT.get("adopted") or {}),
                           "machine_profile": {**IM,
                                               "value": {"profile": "AT_CZ"},
                                               "sources": ["a", "b"]}}
    m_full = build_machine("lbinko", "Lすーぱぁびん娘", "bellco",
                           "https://www.s-bellco.co.jp/products/slot/lbinko/",
                           "2026-08", MAT_FULL)
    t("★★claim3件・2カテゴリ・固有ゲーム性あり → AUTO_INDEXABLE★★",
      _pd.machine_class(m_full) == "AUTO_INDEXABLE")
    # ★どの公式ページで本人性を確かめたかを残す★（2026-08-04・台帳#209）
    m_card = build_machine("lbinko", "Lすーぱぁびん娘", "bellco",
                           "https://www.s-bellco.co.jp/products/slot/lbinko/",
                           "2026-08", MAT, identity_binding="MAKER_LIST_CARD",
                           identity_evidence_ref="sha256:abc #card0")
    t("★★一覧カードで同定したことを機械可読に残す★★",
      m_card["identity"]["identity_binding"] == "MAKER_LIST_CARD"
      and m_card["identity"]["identity_evidence_ref"] == "sha256:abc #card0")
    t("　結び付け方を書かなければ identity に入らない（既存の形のまま）",
      "identity_binding" not in m["identity"])
    t("★★知らない結び付け方は止める★★",
      raises(lambda: build_machine("x", "X", "y",
                                   "https://a.example/products/slot/x/", "2026-09",
                                   {"adopted": {}}, identity_binding="でたらめ")))
    t("★狙い目は空のまま（当サイトの判断なので推測で埋めない）★", m["strategy"] == "")
    t("　型式が取れていれば identity に入り、段階が上がる",
      m["identity"]["regulatory_model_code"] == "Lびん娘NY1"
      and m["identity"]["identity_tier"] == "CATALOG_CODE_MATCHED")
    # ★★導入日は必ず入れる★★（2026-08-29・運営者の指示）
    t("★★導入日が無ければ新台を作らない★★"
      "（トップページの並びが導入日順なので、欠けると並べられない）",
      raises(lambda: build_machine(
          "x", "X", "y", "https://a.example/products/slot/x/", "",
          {"adopted": {}})))
    t("　★空白だけでも断る★",
      raises(lambda: build_machine(
          "x", "X", "y", "https://a.example/products/slot/x/", "   ",
          {"adopted": {}})))
    t("　★月までしか分からなくても通す★（DMMは年月しか出さない機種がある）",
      build_machine("x", "X", "y", "https://a.example/products/slot/x/",
                    "2026-09", {"adopted": {}})["identity"]
      ["market_release_date"] == "2026-09")
    m2 = build_machine("x", "X", "y", "https://a.example/products/slot/x/", "2026-09",
                       {"adopted": {}})
    t("　★機種一覧にも同じ導入日が入る★",
      m2["release_date"] == "2026-09")
    t("　型式が無ければ CATALOG_BOUND のまま",
      m2["identity"]["identity_tier"] == "CATALOG_BOUND"
      and "regulatory_model_code" not in m2["identity"])

    d = build_detail("lbinko", "Lすーぱぁびん娘", "2026-08", MAT)
    txt = json.dumps(d, ensure_ascii=False)
    # ★調べたいのは「値を作文していないか」★
    #   「後で追記します」という説明文に語が出るのは問題ない。
    #   値（数値つきの断定）が入っていないことを見る。
    t("★★集まっていない項目の値を作文しない★★"
      "（天井N G・純増N枚・狙い目N Gのような断定が無い）",
      not re.search(r"(天井|狙い目|純増)[^」』\"]{0,12}?\d", txt))
    t("★★確認できていない項目には『未確認』の箱が用意される★★"
      "（2026-08-04・運営者判断。ページ冒頭の断り書きの代わり）",
      all(any(sec["title"] == title for sec in d["sections"])
          for title in SECTION_ORDER)
      and any(PENDING_TEXT in " ".join(sec.get("body") or [])
              for sec in d["sections"]))
    t("★確認できた値だけが表に入る★",
      ["機械割", "97.3%〜112.5%"] in d["factTable"])
    t("★★型式名は記事に出さない★★（2026-08-09・運営者決定。同定にだけ使う）",
      not any(r[0] == "型式名" for r in d["factTable"])
      and not any("型式名" in " ".join(sec.get("body") or [])
                  for sec in d["sections"]))
    t("★★設定が1〜6の連番だと決めつけない★★（集まった設定だけ出す）",
      [r[0] for r in next(sec for sec in d["sections"]
                          if sec["title"] == "設定示唆まとめ")
       ["tables"][0]["rows"]] == ["設定1", "設定6"])
    t("★★噂の箱は中身ができてから出す★★（2026-08-12・運営者決定）"
      "＝噂や小ネタが無い機種のほうが多く、空の箱は「あるのに載せていない」と読める",
      not any(s.get("type") == "rumor" for s in d["sections"]))
    t("　本文に数値を作文しない（lead に数字が入らない）",
      not re.search(r"\d+\.\d+|\d+G|\d+枚", d["lead"]))
    t("★★確認した日付を読者向けに出さない★★"
      "（古さの申告にしかならず、放置サイトに見える・2026-08-04運営者判断）",
      not __import__("re").search(r"\d{4}年\d{1,2}月\d{1,2}日", txt))
    t("★★読者の『現在』に依存する表現も使わない★★"
      "（時間に言及しなければ、いつ読んでも真になる・Codex74回目の懸念に対応）",
      "現時点" not in txt and "現在" not in txt)
    t("　同じ断りをページ内で繰り返さない（バナーで言っている）",
      sum(1 for sec in d["sections"] for x in sec.get("body", [])
          if "確認が取れた項目だけを掲載" in x) == 0)
    t("★★時間で嘘になる語（導入予定・登場予定・導入前）を書かない★★"
      "（Codex70回目＝8/3導入7機種で「導入予定」のまま公開が続いた実害の再発防止）",
      not any(w in txt for w in STALE_WORDS))
    d2 = build_detail("x", "X", "2026-09", {"adopted": {}})
    t("　材料がゼロでも壊れない（表が空になるだけ）",
      d2["factTable"] == [] and len(d2["sections"]) >= 2)

    t("★★すでにある機種は上書きしない★★",
      raises(lambda: apply("hokuto", {}, {}), "すでに"))

    # ★実際に書き込む経路を確かめる★（2026-07-31）
    #   これまで「すでにある機種は上書きしない」しか試していなかった。
    #   本番のファイルは触らず、使い捨ての場所に向けて書かせる。
    import shutil
    import tempfile
    global MACHINES, DETAILS
    real_m, real_d = MACHINES, DETAILS
    tmpdir = tempfile.mkdtemp(prefix="uchi_apply_")
    try:
        MACHINES = os.path.join(tmpdir, "machines.json")
        DETAILS = os.path.join(tmpdir, "details")
        os.makedirs(DETAILS)
        with open(MACHINES, "w", encoding="utf-8") as f:
            json.dump([{"slug": "aaa", "name": "既存機"}], f, ensure_ascii=False)
        mch = {"slug": "zzz", "name": "テスト機", "status": "preview"}
        det = {"slug": "zzz", "sections": []}
        wrote = apply("zzz", mch, det, allow_no_page=True)
        rows = json.loads(open(MACHINES, encoding="utf-8").read())
        t("★★実際に2つのファイルへ書ける★★（本番では一度も通していなかった）",
          len(wrote) == 2 and len(rows) == 2 and rows[-1]["slug"] == "zzz"
          and os.path.isfile(os.path.join(DETAILS, "zzz.json")))
        t("　既存の機種は消さない", rows[0]["slug"] == "aaa")
        t("　書いたあとに一時ファイルを残さない",
          not [x for x in os.listdir(tmpdir) if x.endswith(".new") or x.endswith(".bak")])

        # ★片方の置き換えに失敗したら、もう片方を元に戻す★
        real_replace = os.replace
        calls = {"n": 0}

        def _flaky(src, dst):
            calls["n"] += 1
            if calls["n"] == 3:          # 3回目＝記事側の置き換え
                raise OSError("わざと失敗させる")
            return real_replace(src, dst)

        before = open(MACHINES, encoding="utf-8").read()
        os.replace = _flaky
        try:
            apply("yyy", {"slug": "yyy", "name": "テスト機2"}, {"slug": "yyy"},
                  allow_no_page=True)
            ok_rollback = False
        except Exception:                # noqa: BLE001
            ok_rollback = True
        finally:
            os.replace = real_replace
        t("★★途中で失敗したら一覧を元に戻す★★（一覧にだけ機種が残らない）",
          ok_rollback and open(MACHINES, encoding="utf-8").read() == before
          and not os.path.isfile(os.path.join(DETAILS, "yyy.json")))
    finally:
        MACHINES, DETAILS = real_m, real_d
        shutil.rmtree(tmpdir, ignore_errors=True)

    t("★★新台は既存の未裏取りページと別の状態名を持つ★★（意味が違うため）",
      build_machine("x", "テスト", "m", "https://m.example/products/slot/x/",
                    "2026-09", {"adopted": {}})["publish_state"]
      == "PREVIEW_VERIFIED_SUBSET")
    t("★★ページを作れないならデータも書かない★★"
      "（一覧に出るのにページが無いと本番が404になる・2026-07-31に確認）",
      can_publish_page("そんな機種はありません") is not None)
    t("　ページがある機種なら止めない", can_publish_page("hokuto") is None)

    # ★古い文言の記事も公開の関所を通る★（2026-08-12・依頼161）
    #   ここだけ新しい文言を直接比べていたので、公開済みの ssb1・prskkm が
    #   **公開の関所と最終監査で拒否**されていた（実データで再現した）。
    t("★★古い文言の記事も契約に合格する★★（公開済み記事が止まらない）",
      not article_contract_problems(_old_wording_article()))
    #   ★対照実験★＝新しい文言だけを見る昔の判定では落ちること
    t("　（対照）昔の判定では落ちる",
      any(x["title"] in TABLE_SECTIONS and x["body"] != [PENDING_TEXT]
          for x in _old_wording_article()["sections"]))
    # ★天井の断り書きは「本物の真」でしか消えない★（2026-08-12・依頼161）
    #   truthy で見ると、外から来た "false" という**文字列**でも消える。
    _mat_false = {"adopted": {}, "need_third": {}, "thin": {},
                  "ceilings": {"adopted": [{"basis": "INDEPENDENT_MULTI",
                                            "kind": "GAMES", "amount": "800",
                                            "unit": "G", "benefit": "AT当選"}],
                               "complete": "false"}}
    _d_false = build_detail("zzz", "試験機", "2026-09", _mat_false)
    _mat_true = json.loads(json.dumps(_mat_false))
    _mat_true["ceilings"]["complete"] = True
    # ★★「全部そろった」には控えの裏付けが要る★★（2026-08-24・Codexの5回目）
    #   ★申告だけでは断り書きは消えない★ので、本物の取り込みで裏付けを入れる。
    _ledger("pw_x", [],
            extra={"ceilings_complete": {"complete": "YES"}})
    _cv_t.merge_into(_mat_true, "pw_x")
    _d_true = build_detail("pw_x", "試験機", "2026-09", _mat_true)
    # ★対照★ 控えが無ければ、申告があっても断り書きは残る
    _mat_claim = json.loads(json.dumps(_mat_false))
    _mat_claim["ceilings"]["complete"] = True
    _d_claim = build_detail("zzz", "試験機", "2026-09", _mat_claim)

    def _ceil_body(d):
        return next(x["body"] for x in d["sections"] if x["title"] == "天井・恩恵")

    t("★★控えの裏付けが無ければ、申告があっても断り書きは残る★★"
      "／★『ほかにも天井があるかも』は読者を守る一文★",
      CEILING_PARTIAL_NOTE in next(
          x["body"] for x in _d_claim["sections"]
          if x["title"] == "天井・恩恵"))
    t("★★天井の網羅性は真偽値の真だけ★★"
      "（文字列の \"false\" で断り書きが消えない）",
      CEILING_PARTIAL_NOTE in _ceil_body(_d_false)
      and CEILING_PARTIAL_NOTE not in _ceil_body(_d_true))
    # ★機械が決められないことは質問として出す★（2026-08-12・運営者決定）
    #   「人が直す項目をなくす。困ったら2AIで判断。それでも無理ならメール」。
    #   黙って空にすると誰も気づかず、その欄は永久に埋まらない。
    def _mat_ceil(*amounts, picked=None):
        # ★型を入れておく★（2026-08-25にv2で「型が無ければ質問する」を足したため）
        #   ここで見たいのは天井の質問だけなので、型の質問は出ない状態にする。
        mm = {"adopted": {"machine_profile": {"value": {"profile": "AT_CZ"}}},
              "need_third": {}, "thin": {},
              "ceilings": {"adopted": [{"basis": "INDEPENDENT_MULTI",
                                        "kind": "GAME", "amount": a, "unit": "G",
                                        "benefit": "AT当選"} for a in amounts]}}
        if picked:
            mm["adopted"]["checker_ceiling"] = {"value": {"games": picked}}
        return mm

    t("★★天井が1つなら機械が決めてよい★★",
      (build_checker(_mat_ceil("1000")) or {}).get("normal") == {"ceiling": 1000}
      and not checker_questions(_mat_ceil("1000")))
    #   ★入れるものが何も無ければ checker ごと作らない★ので None になる。
    #   大事なのは「黙って終わらせず、質問が必ず1件出ること」。
    t("★★天井が2つ以上なら決めずに2AIへ質問する★★（黙って空にしない）",
      build_checker(_mat_ceil("800", "1200")) is None
      and len(checker_questions(_mat_ceil("800", "1200"))) == 1)
    t("★★2AIが決めたら、その値を使い質問は消える★★",
      (build_checker(_mat_ceil("800", "1200", picked="1200")) or {})
      .get("normal") == {"ceiling": 1200}
      and not checker_questions(_mat_ceil("800", "1200", picked="1200")))
    t("★★出典に無い値を答えても採らない★★（2AIでも値は発明できない）",
      build_checker(_mat_ceil("800", "1200", picked="999")) is None)
    # ★答えがあっても、いまの候補に無ければ聞き直す★（2026-08-12・依頼163の1）
    #   出典が更新されて候補が変わると、採用もされず質問も消え、
    #   その欄が永久に空のままになる（誰も気づけない）。
    t("★★候補に無い答えなら質問し続ける★★（採用も質問も消えるのを防ぐ）",
      len(checker_questions(_mat_ceil("800", "1200", picked="999"))) == 1)
    t("　候補に有る答えなら質問は消える",
      not checker_questions(_mat_ceil("800", "1200", picked="1200")))

    # ★P-WORLDの機種ページから記事の名前を作る★（2026-08-12）
    #   末尾が数字なので、そのままだと英字で始まる決まりに合わず止まっていた。
    t("★★DMMのURLからは dmm_<機種ID> を作る★★（2026-08-16・台帳#376）",
      slug_from_url("https://p-town.dmm.com/machines/5049") == "dmm_5049"
      and slug_from_url("https://p-town.dmm.com/machines/5049/") == "dmm_5049")
    t("　★別サイトの似たURLでは同じslugを作らない★（ホストと道筋まで見る）",
      raises(lambda: slug_from_url("https://example.com/machines/5049")))
    t("★★P-WORLDのURLからは pw_<機種ID> を作る★★",
      slug_from_url("https://www.p-world.co.jp/machine/database/10513") == "pw_10513"
      and slug_from_url("https://www.p-world.co.jp/machine/database/10513/")
      == "pw_10513")
    t("　メーカー公式のURLは今までどおり",
      slug_from_url("https://www.kitadenshi.co.jp/slot/myjuggler6/") == "myjuggler6")
    t("★★P-WORLDの身元の結び付け方を受け付ける★★",
      "PWORLD_MACHINE_PAGE" in IDENTITY_BINDINGS)
    # ★★DMM単独の名乗りが、監査まで通るか★★（2026-08-24・Codexの16回目）
    #   ★記事づくりと監査を別々に試験していたので見えなかった★＝
    #   記事は「（DMMぱちタウン単独確認）」と書くのに、
    #   監査17は「DMM」「ぱちタウン」を無条件でNGにしていた。
    #   ＝★運営者が決めた例外を使った記事は、一度も公開できなかった★。
    _d_ss_txt = json.dumps(_d_ss, ensure_ascii=False)
    import audit_site as _as16
    # ★★監査17そのものを回す★★（呼び出し側の分岐まで通す）
    #   ★処理を呼ぶだけでは、監査が実際にそれを通しているか分からない★
    #   （前の版はそうなっていて、壊し方が捕まえられなかった）。
    #   本物の書類には触らず、一時の置き場を監査に見せる。
    import pathlib as _pl16
    import shutil as _sh16
    import tempfile as _tf16
    _d16 = _tf16.mkdtemp(prefix="audit17_")
    _md16 = _pl16.Path(_d16) / "assets" / "data" / "machine-details"
    _md16.mkdir(parents=True, exist_ok=True)
    (_md16 / "zzz_ss.json").write_text(_d_ss_txt, encoding="utf-8")
    _base16 = _as16.BASE
    try:
        _as16.BASE = _pl16.Path(_d16)
        _ng16 = _as16.check_17_external_site_names([])
        t("★★DMM単独の名乗りは、監査17を通る★★"
          "／★通らないと、その例外を使った記事は永久に公開できない★",
          not _ng16)
        # ★対照★ 名乗り以外で他サイト名が出たら、ちゃんと止まる
        (_md16 / "zzz_bad.json").write_text(
            '{"sections": [{"body": ["スロパチクエストによると"]}]}',
            encoding="utf-8")
        t("　（対照）名乗り以外で他サイト名が出たら、ちゃんと止まる",
          _as16.check_17_external_site_names([]))
    finally:
        _as16.BASE = _base16
        _sh16.rmtree(_d16, ignore_errors=True)


    # ─── ★発行の切替点が1つか★（2026-08-26・Codex31〜32回目）───────
    #   ★名乗りと判定書を別々に決めていないこと★を、実際に切り替えて見る。
    _keep_emit = _pd.EMIT_SCHEMA
    _keep_en = _pd.ENABLED_PUBLICATION_SCHEMAS
    try:
        def _emit(slug="zzz_emit"):
            return build_machine(slug, "試験", "試験メーカー",
                                 "https://m.example/products/slot/zzz_emit/",
                                 "2026-09-01", _mat_bonus)

        _m_now = _emit()
        t("　いま発行する版で、名乗りと判定書がそろっている",
          _m_now["publication_policy"] == _pd.EMIT_SCHEMA
          and _m_now["page_decision"]["schema_version"] == _pd.EMIT_SCHEMA)
        t("　作った物がそのまま置ける（区分の判定を通る）",
          _pd.machine_class(_m_now, {"mode": "normal"}).startswith("AUTO"))
        # ★1か所だけ切り替えると、名乗りも判定書も一緒に変わる★
        _other = (_pd.SCHEMA if _pd.EMIT_SCHEMA == _pd.SCHEMA_V2
                  else _pd.SCHEMA_V2)
        _pd.EMIT_SCHEMA = _other
        _m_alt = _emit()
        t("★★EMIT_SCHEMA を変えるだけで、名乗りも判定書も一緒に変わる★★"
          "／★別々に決めていると、片方だけ切り替わって食い違う★",
          _m_alt["publication_policy"] == _other
          and _m_alt["page_decision"]["schema_version"] == _other)
        # ★置いてよい版でなければ、作る前に止まる★
        _pd.ENABLED_PUBLICATION_SCHEMAS = tuple(
            s for s in _pd.SCHEMAS if s != _other)
        try:
            _emit()
            _emit_stopped = False
        except BuildError as _e_em:
            _emit_stopped = "置けません" in str(_e_em)
        t("★★置いてよい版でなければ、新台を作る前に止まる★★"
          "／★止めないと、作れるのに置けない機種を毎晩作って公開0件が続く★",
          _emit_stopped)
    finally:
        _pd.EMIT_SCHEMA = _keep_emit
        _pd.ENABLED_PUBLICATION_SCHEMAS = _keep_en
    t("　試験のあとで発行の版が戻っている",
      _pd.EMIT_SCHEMA == _keep_emit
      and _pd.ENABLED_PUBLICATION_SCHEMAS == _keep_en)

    # ─── ★ボーナス確率の通し確認★（2026-08-26）────────────────
    #   ★HTML → 収集 → 採用 → 判定書 → 記事 を1本で通す★
    #   （部品ごとの試験は全部緑でも、繋ぐと矛盾することがある＝罠⑬）
    import spec_lookup as _sp_e2e

    def _bonus_html(big1="1/273.1"):
        return ("<html><body><table>"
                "<tr><th>設定</th><th>BIG</th><th>REG</th><th>合算</th></tr>"
                f"<tr><td>設定1</td><td>{big1}</td><td>1/439.8</td>"
                "<td>1/168.5</td></tr>"
                "<tr><td>設定6</td><td>1/240.1</td><td>1/240.1</td>"
                "<td>1/120.0</td></tr>"
                "</table></body></html>")

    _got_a, _ = _sp_e2e.bonus_matrix_from_tables(_bonus_html())
    _got_b, _ = _sp_e2e.bonus_matrix_from_tables(_bonus_html())
    t("★★①収集：本物の抽出器が表を読める★★", _got_a and _got_a == _got_b)
    # ★★ボーナス確率が採れないなら、2AIへ質問を出す★★（2026-08-26・実測）
    #   ★表を持っている出典が1社しかない★ので、機械だけでは永久に採れない。
    # ★★機械が読めなかったものを、質問にする★★（2026-08-29・本筋）
    #   ★これが無かったので、毎晩「採用=0項目」で終わっていた★
    #   （実測：16日間・25回試して2機種とも1文字も記事にならなかった）
    _pr = ["天井: p-town.dmm.com を使えませんでした"
           "（天井の記述はあるが採れませんでした（要確認））",
           "CZ「石兵八陣」: 独立した出典が2票に届きません（出典1件・1票）",
           "CZかもしれないが採れなかった語: 7連はチャンス・のチャンス",
           "型式名: 型式名がまだどの名鑑にも載っていません"]
    # ★★天井が2つある機種は、見出しで区別する★★（2026-09-07・台帳#581）
    #   ★実際に公開が止まった★＝スマスロ リコリス・リコイル（本日導入・
    #   人気12位）が、AT間850G／CZ間600G の2行を
    #   ★監査36に「同じ見出しの行が2つ＝重複」と判定され★書けなかった。
    #   ★守りは弱めない★＝数え方が書かれていない同名の行は今までどおり止まる。
    import grow_legacy as _gl36

    def _ceil_labels(rows):
        _m = {"ceilings": {"adopted": rows}, "adopted": {}}
        _d = build_detail("zzz_c", "テスト機", "2026-09-07", _m)
        _b = next((x.get("body") or [] for x in _d["sections"]
                   if x.get("title") == "天井・恩恵"), [])
        out = []
        for x in _b:
            mt = _gl36._LABELED.match(str(x).strip())
            if mt:
                out.append(_gl36._canon_label(mt.group("label")))
        return out

    _bs = "INDEPENDENT_MULTI"
    _two = _ceil_labels([
        {"kind": "GAME", "amount": "850", "unit": "G", "counted": "AT間",
         "benefit": "AT突入", "basis": _bs},
        {"kind": "GAME", "amount": "600", "unit": "G", "counted": "CZ間",
         "benefit": "CZ突入", "basis": _bs}])
    t("★★天井が2つある機種は、見出しが重ならない★★"
      "（★重なると監査36に止められて永久に検索へ載らない★・台帳#581）",
      len(_two) == 2 and len(set(_two)) == 2)
    t("　★数え方を見出しへ移す★（同じことを本文と2度書かない）",
      any("AT間" in x for x in _two) and any("CZ間" in x for x in _two))
    _one = _ceil_labels([
        {"kind": "GAME", "amount": "850", "unit": "G", "counted": "AT間",
         "benefit": "AT突入", "basis": _bs}])
    t("　★天井が1つなら書き方は変えない★（無用な書き換えを起こさない）",
      _one == ["ゲーム数天井"])
    # ★★守りを弱めていないこと★★＝数え方が無い同名の行は重なったまま
    #   （「**天井**：1000G」と「**天井**：1200G」のような本物の食い違いを
    #     見逃さない）
    _bad = _ceil_labels([
        {"kind": "GAME", "amount": "1000", "unit": "G", "benefit": "AT突入",
         "basis": _bs},
        {"kind": "GAME", "amount": "1200", "unit": "G", "benefit": "AT突入",
         "basis": _bs}])
    t("★★数え方が書かれていない同名の行は、今までどおり重なる★★"
      "（★守りを弱めていない＝本物の食い違いは止まる★）",
      len(_bad) == 2 and len(set(_bad)) == 1)

    # ★★リセットの欄でも、見出しが重ならない★★（2026-09-08・罠㊺）
    #   ★今朝、天井の欄で直した形が、ここにそのまま残っていた★＝
    #   スマスロ リコリス・リコイル（本日導入・人気12位）の書き込みが
    #   実際に監査36で取り消された
    #   （**設定変更後の天井**：250G ／ **設定変更後の天井**：600G）。
    #   ★直したら、その場所にある項目を全部数え上げること★。
    def _reset_labels(rows):
        _m = {"resets": {"adopted": rows}, "adopted": {}}
        _d = build_detail("zzz_r", "テスト機", "2026-09-08", _m)
        _b = next((x.get("body") or [] for x in _d["sections"]
                   if x.get("title") == "朝一・リセット情報"), [])
        out = []
        for x in _b:
            mt = _gl36._LABELED.match(str(x).strip())
            if mt:
                out.append(_gl36._canon_label(mt.group("label")))
        return out

    _rs2 = _reset_labels([
        {"kind": "CEILING_SHORTENED", "games": "250", "counted": "CZ間",
         "basis": _bs},
        {"kind": "CEILING_SHORTENED", "games": "600", "counted": "AT間",
         "basis": _bs}])
    t("★★リセットの天井が2つある機種は、見出しが重ならない★★"
      "（★重なると監査36に止められて永久に検索へ載らない★・罠㊺）",
      len(_rs2) == 2 and len(set(_rs2)) == 2)
    _rs1 = _reset_labels([
        {"kind": "CEILING_SHORTENED", "games": "250", "counted": "CZ間",
         "basis": _bs}])
    t("　★1つなら書き方は変えない★（無用な書き換えを起こさない）",
      _rs1 == ["設定変更後の天井"])
    _rsbad = _reset_labels([
        {"kind": "CEILING_SHORTENED", "games": "250", "basis": _bs},
        {"kind": "CEILING_SHORTENED", "games": "600", "basis": _bs}])
    t("　★区別が書かれていない同名の行は、今までどおり重なる★"
      "（守りを弱めていない）",
      len(_rsbad) == 2 and len(set(_rsbad)) == 1)

    # ★★基本情報表にも同じ区別が入っているか★★（2026-09-08・Codexの指摘1）
    #   ★直す前は本文だけ区別され、基本情報表は
    #     「ゲーム数天井 850G」「ゲーム数天井 600G」のままページ上部に出ていた★。
    #   ★監査36は本文（sections[].body）しか見ない★ので、
    #   この抜けは監査でも試験でも見つからなかった。
    #   ＝読者がどちらがAT間でどちらがCZ間か判断できない表示が公開される経路。
    def _ceil_facts(rows):
        _m = {"ceilings": {"adopted": rows}, "adopted": {}}
        _d = build_detail("zzz_c", "テスト機", "2026-09-07", _m)
        return [r for r in (_d.get("factTable") or []) if "天井" in str(r[0])]

    _f2 = _ceil_facts([
        {"kind": "GAME", "amount": "850", "unit": "G", "counted": "AT間",
         "benefit": "AT突入", "basis": _bs},
        {"kind": "GAME", "amount": "600", "unit": "G", "counted": "CZ間",
         "benefit": "CZ突入", "basis": _bs}])
    t("★★基本情報表の見出しも重ならない★★"
      "（★本文だけ直しても、ページ上部の表で読者が取り違える★）",
      len(_f2) == 2 and len({r[0] for r in _f2}) == 2
      and any("AT間" in r[0] for r in _f2)
      and any("CZ間" in r[0] for r in _f2))
    t("　★本文と基本情報表がまったく同じ見出しを使う★"
      "（別々に作ると、片方だけ直した状態に戻る）",
      [r[0] for r in _f2] == _two)
    # ★描き方の試験★＝2AIの控えの行（_from）を本物の控え無しで描くので、根拠の検査だけその間外す
    #   （控えの実在は require_basis の試験が別に見る）。★必ず戻す★
    _rb_keep = globals()["require_basis"]
    globals()["require_basis"] = lambda *_a, **_k: None
    try:
        # ★★液晶ゲーム数／実ゲーム数は、天井が1つでも基本情報表に出す★★（2026-12-09・Codex review371）
        _fk = _ceil_facts([{"kind": "GAME", "amount": "999", "unit": "G", "counted": "通常時",
                            "count_note": "液晶ゲーム数", "benefit": "AT突入", "basis": _bs, "_from": "confirmed_values"}])
        t("★★天井が1つでも、基本情報表の値に「（液晶ゲーム数）」が付く★★",
          len(_fk) == 1 and str(_fk[0][1]).startswith("999G（液晶ゲーム数）"))
        _fk2 = _ceil_facts([{"kind": "GAME", "amount": "999", "unit": "G", "counted": "通常時",
                             "count_note": "液晶ゲーム数", "benefit": "AT突入", "basis": _bs, "_from": "confirmed_values"},
                            {"kind": "GAME", "amount": "1200", "unit": "G", "counted": "通常時",
                             "count_note": "実ゲーム数", "benefit": "AT突入", "basis": _bs, "_from": "confirmed_values"}])
        t("　★見出しに入っていれば値には重ねない★",
          sorted(r[0] for r in _fk2) == ["ゲーム数天井（通常時・実ゲーム数）", "ゲーム数天井（通常時・液晶ゲーム数）"]
          and all("（液晶ゲーム数）" not in str(r[1]) and "（実ゲーム数）" not in str(r[1]) for r in _fk2))
        _rk = {"resets": {"adopted": [{"kind": "CEILING_SHORTENED", "games": "300", "count_note": "実ゲーム数",
                                       "basis": _bs, "_from": "confirmed_values"}]}, "adopted": {}}
        _rkb = next((x.get("body") or [] for x in build_detail("zzz_r", "テスト機", "2026-09-08", _rk)["sections"]
                     if x.get("title") == "朝一・リセット情報"), [])
        t("★★設定変更後の天井の行にも「（実ゲーム数）」が付く★★",
          any(str(x).startswith("**設定変更後の天井**：300G（実ゲーム数）") for x in _rkb))
        _rk2 = _reset_labels([
            {"kind": "CEILING_SHORTENED", "games": "300", "counted": "AT間", "count_note": "液晶ゲーム数",
             "basis": _bs, "_from": "confirmed_values"},
            {"kind": "CEILING_SHORTENED", "games": "500", "counted": "AT間", "count_note": "実ゲーム数",
             "basis": _bs, "_from": "confirmed_values"}])
        t("★★同じ区間の液晶と実の設定変更後の天井は、見出しで見分ける★★（Codex review372 の4＝監査36で止まった）",
          len(_rk2) == 2 and len(set(_rk2)) == 2)
        _rk3 = _reset_labels([
            {"kind": "CEILING_SHORTENED", "games": "300", "counted": "AT間", "count_note": "液晶ゲーム数",
             "basis": _bs, "_from": "confirmed_values"},
            {"kind": "CEILING_SHORTENED", "games": "500", "count_note": "液晶ゲーム数",
             "basis": _bs, "_from": "confirmed_values"}])
        t("★★設定変更後の天井で区間のある行と無い行が混ざるときは見出しで分けない★★（review376 の3＝監査36に止めさせる）",
          len(_rk3) == 2 and len(set(_rk3)) == 1)
    finally:
        globals()["require_basis"] = _rb_keep
    # ★★片方だけ数え方があるときは区別しない★★（2026-09-08・Codexの「防御の厚み」）
    #   区別すると「ゲーム数天井（AT間）」と「ゲーム数天井」に分かれ、
    #   ★監査36を通ってしまう★のに読者にはどちらか分からない。
    _mix = _ceil_labels([
        {"kind": "GAME", "amount": "1000", "unit": "G", "counted": "AT間",
         "benefit": "AT突入", "basis": _bs},
        {"kind": "GAME", "amount": "1200", "unit": "G", "benefit": "AT突入",
         "basis": _bs}])
    t("★★片方にしか数え方が無いときは区別しない★★"
      "（★中途半端に分けると監査36を素通りして、読者が取り違える★）",
      len(_mix) == 2 and len(set(_mix)) == 1)
    # ★★空白だけの数え方を「値あり」と数えない★★
    #   （2026-09-08・Codexの再提出レビュー）
    #   ★直す前は「AT間」と「   」が両方とも値ありかつ互いに違うと判定され★、
    #   「ゲーム数天井（AT間）」と「ゲーム数天井（   ）」に分かれて
    #   監査36を素通りしていた。確定値の counted は任意項目で、
    #   空白だけの値を拒否していないので実際に届きうる。
    def _mk2(a, b_):
        return [{"kind": "GAME", "amount": "850", "unit": "G", "counted": a,
                 "benefit": "AT突入", "basis": _bs},
                {"kind": "GAME", "amount": "600", "unit": "G", "counted": b_,
                 "benefit": "CZ突入", "basis": _bs}]

    for _blank in ("   ", "　", "\t"):
        t("★★空白だけの数え方では区別しない★★"
          "（★区別すると『ゲーム数天井（　）』が監査36を素通りする★）",
          len(set(_ceil_labels(_mk2("AT間", _blank)))) == 1)
    t("★★前後の空白が違うだけなら、同じ数え方として扱う★★"
      "（『AT間』と『 AT間 』を別物にすると、意味の無い区別が公開される）",
      len(set(_ceil_labels(_mk2("AT間", " AT間 ")))) == 1)
    t("　★空白をそろえても、本当に違う数え方はいままでどおり区別する★",
      _ceil_labels(_mk2(" AT間 ", "CZ間"))
      == ["ゲーム数天井（AT間）", "ゲーム数天井（CZ間）"])

    _uq = unresolved_questions(_pr, ["https://example.invalid/a"])
    t("★★読めなかったものが質問になる★★"
      "／★これが無くて、出典はあるのに毎晩0項目で終わっていた★",
      len(_uq) == 1 and "読む先" in _uq[0]
      and "取り出せませんでした" in _uq[0]
      and "1つの出典にしか" in _uq[0])
    # ★★「何を」と「どこを」は同じ問いに入れる★★（2026-09-08・Codexの指摘3）
    #   ★分けると台帳で別の案件になり、既定で1件しか出ないので、
    #     片方には読む先が無く、もう片方には何を探すかが無い★。
    t("★★「何を」と「どこを」が同じ問いに入っている★★"
      "（★分けると台帳で別々の案件になり、どちらも役に立たない★）",
      len(_uq) == 1
      and _uq[0].index("取り出せませんでした") < _uq[0].index("読む先"))
    t("　★読む先を途中で切らない★"
      "（★なな徹は1機種で43本ある＝切ると狙い目のページが落ちる★）",
      all(("https://example.invalid/%d" % i) in
          unresolved_questions(_pr, ["https://example.invalid/%d" % j
                                     for j in range(60)])[0]
          for i in (0, 41, 59)))
    # ★★問題が多い機種でも「全部ではない」が落ちない★★
    #   （2026-09-08・Codexの指摘2）★直す前は問題の末尾に足していた★ので、
    #   先に12件たまると**この知らせだけが落ちた**＝
    #   いちばん材料が足りない機種で「全部読んだ前提」にさせていた。
    _many = ["天井%d: 記述はあるが採れませんでした" % i for i in range(20)]
    _many.append("下位ページを全部は並べられませんでした（試験）")
    t("★★読み取り失敗が20件あっても、"
      "『読む先が全部ではない』は必ず出る★★"
      "（★落ちると、いちばん材料が足りない機種で全部読んだ前提にさせる★）",
      "読む先が全部ではありません" in unresolved_questions(_many, ["u"])[0])
    # ★出典そのものを読めなかった側も、同じように落とさない★
    #   （2026-09-08・Codexの指摘）
    _many2 = ["天井%d: 記述はあるが採れませんでした" % i for i in range(20)]
    _many2.append("読めなかった出典があります（取れない）: example.com")
    t("★★出典を読めなかったことも、問題が多い機種で落とさない★★",
      "取れなかった出典があります" in unresolved_questions(_many2, ["u"])[0])
    t("★★確認できなければ決めない、を必ず添える★★"
      "（★材料が欠けていても『読んで決めてください』だけだと断定させる★）",
      "確認できなければ決めません" in _uq[0]
      and "独立した発行元2つ" in _uq[0])
    t("　★機械が読めた話（型式名が無い等）は混ぜない★",
      not any("型式名がまだ" in x for x in _uq))
    t("　★読めなかったものが無ければ、質問も出さない★",
      unresolved_questions(["型式名: 型式名がまだ載っていません"]) == []
      and unresolved_questions([]) == [])
    t("　★同じ理由を二重に出さない★",
      unresolved_questions([_pr[0], _pr[0]])[0].count("・★") == 1)

    _q_no_bp = checker_questions({"adopted": {
        "machine_profile": {**IM, "value": {"profile": "BONUS"},
                            "sources": ["a", "b"]}}})
    t("★★ボーナスタイプで確率が採れていなければ質問を出す★★"
      "／★出さないと、その機種は永久に検索へ載せられない★",
      any("ボーナス確率" in q for q in _q_no_bp))
    _q_has_bp = checker_questions({"adopted": {
        "machine_profile": {**IM, "value": {"profile": "BONUS"},
                            "sources": ["a", "b"]},
        "bonus_prob": {**IM, "value": _got_a, "sources": ["a", "b"]}}})
    t("　採れていれば質問は出さない",
      not any("ボーナス確率" in q for q in _q_has_bp))
    _q_at = checker_questions({"adopted": {
        "machine_profile": {**IM, "value": {"profile": "AT_CZ"},
                            "sources": ["a", "b"]}}})
    t("　AT機には聞かない（ボーナス確率は要らない）",
      not any("ボーナス確率" in q for q in _q_at))

    _mat_e2e = {"adopted": {
        "machine_profile": {**IM, "value": {"profile": "BONUS"},
                            "sources": ["a", "b"]},
        "ceiling_state": {**IM, "value": {"state": "NONE"},
                          "sources": ["a", "b"]},
        "bonus_prob": {**IM, "value": _got_a, "sources": ["a", "b"]},
        "payout_range": {**IM, "value": {"low": 97.0, "high": 110.0,
                                         "unit": "%"}, "sources": ["a", "b"]},
        "games_per_50": {**IM, "value": {"games": 36.1},
                         "sources": ["a", "b"]}}}
    _dec_e2e = _pd.decide_v2(_mat_e2e)
    t("★★②判定書：BONUS型でも検索に載せられる★★"
      "／★これが無いとジャグラー系は永久に AUTO_PENDING★",
      _dec_e2e["indexable"] is True
      and "NO_BONUS_PROB" not in _dec_e2e["reason_codes"])
    t("　ボーナス確率が無ければ載せない（対照）",
      _pd.decide_v2({"adopted": {k: v for k, v in
                                 _mat_e2e["adopted"].items()
                                 if k != "bonus_prob"}})["indexable"] is False)
    t("　claim は表全体で1件（設定・列で水増ししない）",
      _dec_e2e["claims"].count("bonus_prob") == 1)
    t("★★③話題：設定の欄が『未確認』でなくなる★★",
      "setting" not in _dec_e2e["pending_topics"])

    _art_e2e = build_detail("zzz_bonus", "試験ボーナス機", "2026-09-01",
                            _mat_e2e)
    _settei = [s for s in _art_e2e["sections"]
               if s.get("title") == "設定示唆まとめ"]
    _tbl = [x for s in _settei for x in (s.get("tables") or [])
            if x.get("label") == "ボーナス確率"]
    t("★★④記事：設定示唆まとめに表が出る★★", len(_tbl) == 1)
    t("　列は BIG / REG / 合算（内部の鍵は出さない）",
      _tbl and _tbl[0]["headers"] == ["設定", "BIG", "REG", "合算"])
    t("　値がそのまま出る（作り直さない）",
      _tbl and _tbl[0]["rows"][0] == ["設定1", "1/273.1", "1/439.8", "1/168.5"])
    # ★★モード・ゾーンの箱★★（2026-09-02・台帳#523の②）
    _MT = [{"headers": ["モード", "見分け方", "次に期待できるところ"],
            "rows": [["天国", "赤背景", "次回天井が短縮"]]}]
    t("★★モード：未確認なら欄ごと出さない★★（運営者の判断）",
      mode_section("UNKNOWN", _MT) is None)
    _none = mode_section("NONE_CONFIRMED")
    t("★モード：「無い」ときははっきり書く★"
      "／★「未確認」と出すと、読者が『調べれば何かある』と誤解する★",
      _none["title"] == MODE_TITLE and _none["body"] == [NO_MODE_TEXT])
    t("　「無い」ときは表を出さない", "tables" not in _none)
    _has = mode_section("HAS", _MT)
    t("　「ある」ときは表を出す",
      _has["type"] == "table" and len(_has["tables"]) == 1)
    t("★★表には「確認できたものだけ」と添える★★（Codexのレビュー34）"
      "／★これが無いと、片方だけ確認できた状態で『無い』と誤解される★",
      _has["tables"][0]["note"] == MODE_NOTE)
    t("★「ある」のに中身が無ければ出さない★（空の表を出さない）",
      mode_section("HAS", []) is None)
    t("　行の列数が見出しと違えば断る",
      _raises(lambda: mode_section(
          "HAS", [{"headers": ["a", "b"], "rows": [["x"]]}])))
    t("　見出しが無ければ断る",
      _raises(lambda: mode_section("HAS", [{"rows": [["x"]]}])))
    t("　知らない状態は断る", _raises(lambda: mode_section("なにか", _MT)))

    # ★★任意の箱は「在るときだけ」数える★★
    _base = {"sections": [{"title": x} for x in SECTION_ORDER]}
    t("　箱が無ければ、並びも増えない",
      expected_titles(_base) == list(SECTION_ORDER))
    _with = {"sections": [{"title": SECTION_ORDER[0]},
                          {"title": SECTION_ORDER[1]},
                          {"title": MODE_TITLE}]
             + [{"title": x} for x in SECTION_ORDER[2:]]}
    t("★モード：在れば「基本スペック」の次に数える★",
      expected_titles(_with)[:3]
      == [SECTION_ORDER[0], SECTION_ORDER[1], MODE_TITLE])
    t("　噂の箱と一緒でも並びが崩れない",
      expected_titles({"sections": _with["sections"]
                       + [{"title": RUMOR_SECTION["title"]}]})[-1]
      == RUMOR_SECTION["title"])

    # ★★両方の形が契約を通ること★★（2026-09-02・通し確認が捕まえた）
    #   ★TABLE_SECTIONS に入れると「無い」の形が必ず断られる★
    _mk = {"sections": [{"title": x, "body": ["本文です。"]}
                        for x in SECTION_ORDER]}

    def _with_mode(sec):
        d = {"sections": list(_mk["sections"])}
        d["sections"] = d["sections"][:2] + [sec] + d["sections"][2:]
        return article_contract_problems(d)

    t("★モード：表の形が契約を通る★",
      not [x for x in _with_mode(mode_section("HAS", _MT))
           if MODE_TITLE in x])
    t("★★モード：「ありません」の本文だけの形も契約を通る★★"
      "／★表が必須の名簿に入れると、この形が必ず断られる★",
      not [x for x in _with_mode(mode_section("NONE_CONFIRMED"))
           if MODE_TITLE in x])

    t("★控えが無ければ、モードの箱は作らない★（いまの記事は変わらない）",
      mode_box_for("zzz_none", {"complete": True, "fp": "sha256:x"}) is None)
    t("★証拠の集合が渡されなければ、控えを使わない★（古い判断で書かない）",
      mode_box_for("zzz_none", None) is None)

    t("　7つの箱の構成は変わらない",
      [s["title"] for s in _art_e2e["sections"]] == list(SECTION_ORDER))

    # ★合算が無い機種★＝列ごと出さない（★計算して埋めない★）
    _no_total, _ = _sp_e2e.bonus_matrix_from_tables(
        _bonus_html().replace("<th>合算</th>", "<th>備考</th>"))
    _mat_nt = {"adopted": {**_mat_e2e["adopted"],
                           "bonus_prob": {**IM, "value": _no_total,
                                          "sources": ["a", "b"]}}}
    _art_nt = build_detail("zzz_bonus2", "試験ボーナス機2", "2026-09-01",
                           _mat_nt)
    _tbl_nt = [x for s in _art_nt["sections"]
               if s.get("title") == "設定示唆まとめ"
               for x in (s.get("tables") or [])
               if x.get("label") == "ボーナス確率"]
    t("★★合算が無ければ列を出さない（計算して埋めない）★★",
      _tbl_nt and _tbl_nt[0]["headers"] == ["設定", "BIG", "REG"])
    # ★壊れた値は記事づくりの手前で止まる★
    _bad_mat = {"adopted": {**_mat_e2e["adopted"],
                            "bonus_prob": {**IM, "value": {"1": "1/300"},
                                           "sources": ["a", "b"]}}}
    try:
        build_detail("zzz_bonus3", "試験3", "2026-09-01", _bad_mat)
        _bad_stopped = False
    except _sp_e2e.BonusShapeError:
        _bad_stopped = True
    t("★★壊れた形は記事を作る前に止まる（黙って読み飛ばさない）★★",
      _bad_stopped)

    # ★★機械割の範囲を、確認済みの設定別の値から書く★★（2026-08-27・運営者の判断）
    #   ★新しい数字は作らない★＝その表に載っている値の端をそのまま指す。
    _rate6 = {**IM, "value": {"1": "97.0%", "2": "98.0%", "5": "105.3%",
                              "6": "109.4%"}, "sources": ["a", "b"]}
    t("★★設定別の値から範囲を作る（一番下と一番上をそのまま）★★",
      payout_range_view({"payout_rate": _rate6})[:2] == (97.0, 109.4))
    t("　採れている範囲があればそちらを使う",
      payout_range_view({"payout_range": {**IM, "value":
                                          {"low": 97.0, "high": 110.0}},
                         "payout_rate": _rate6})[:2] == (97.0, 110.0))
    # ★飛ばしても2つ以上残る材料で試す★（2026-08-27・壊し方の道具が指摘）
    #   ★直す前の試験は、飛ばした結果「値が1つ」になっていたので、
    #     隣の検査（設定が1つなら作らない）に助けられて緑だった★
    t("★読めない値が1つでもあれば作らない（勝手に飛ばさない）★",
      payout_range_view({"payout_rate": {**IM, "value":
                                         {"1": "約97%前後", "2": "98.0%",
                                          "6": "109.4%"}}})
      is None)
    t("　設定が1つだけなら「範囲」にしない",
      payout_range_view({"payout_rate": {**IM, "value": {"1": "97.0%"}}})
      is None)
    t("　値そのものが無ければ作らない",
      payout_range_view({}) is None)
    # ★★2AIの確定値からは作らない★★（2026-08-27）
    #   ★裏付けが話題をまたぐから★＝確定値の設定別の出玉率は
    #   「設定示唆まとめ」の裏付けとして控えてある。そこから
    #   「基本スペック」の要約行を作ると、判定書と記事が食い違う
    #   （通しの試験＝recheck が実際に赤を出した）。
    # ★★2AIの確定値からも書く★★（2026-09-09・台帳#601）
    #   ★直す前は書かなかった★ので、2AIで正しく確定させた瞬間に
    #   「機械割◯〜◯%」の行が消え、見張りが書き込みを止めた
    #   ＝★確定させるほど、その機種が公開できなくなる★（実測6機種）。
    #   ★いまの線は「裏付けの強さ」★＝どこから来た値かは問わない。
    t("★★2AIの確定値からも機械割の範囲を書く★★"
      "（★書かないと、正しく確定させた機種ほど公開できなくなる★）",
      payout_range_view({"payout_rate": {**IM, "_from": "confirmed_values",
                                         "value": {"1": "97.3%",
                                                   "6": "110.5%"}}})
      [:2] == (97.3, 110.5))
    t("　（対照）数えられる裏付けが無ければ書かない"
      "（★判定書が「未確認」と言うのに記事が書くと食い違う★）",
      payout_range_view({"payout_rate": {"_from": "confirmed_values",
                                         "value": {"1": "97.3%",
                                                   "6": "110.5%"}}}) is None)
    # ★通しで確かめる★＝記事の本文に実際に出るところまで
    _mat_rate = {"adopted": {k: v for k, v in _mat_e2e["adopted"].items()
                             if k != "payout_range"}}
    _mat_rate["adopted"]["payout_rate"] = _rate6
    def _spec_rows(det):
        """基本スペックの表の行（★2026-09-01に本文から表へ変えた★）。"""
        # ★例外で落とさない★（2026-09-01・壊し方の確認で判明＝
        #   落ちただけでは「守りがある証拠」にならない）
        sec = [s for s in det["sections"] if s["title"] == "基本スペック"][0]
        return ((sec.get("tables") or [{}])[0] or {}).get("rows") or []

    _det_rate = build_detail("zzz_rate", "試験R", "2026-09-01", _mat_rate)
    _rows_rate = _spec_rows(_det_rate)
    t("★★記事の表に「97.0%〜109.4%」と出る★★",
      any(r[0] == "機械割" and "97.0%〜109.4%" in r[1] for r in _rows_rate))
    t("　範囲も設定別の値も無ければ『未確認』のまま",
      any(r[0] == "機械割" and PENDING_ITEM in r[1] for r in _spec_rows(
          build_detail("zzz_norate", "試験N", "2026-09-01",
                       {"adopted": {k: v for k, v in
                                    _mat_e2e["adopted"].items()
                                    if k != "payout_range"}}))))
    t("★★基本スペックの種別は table★★"
      "（settei にすると、バッジ付きの表として描かれてしまう）",
      [s for s in _det_rate["sections"]
       if s["title"] == "基本スペック"][0].get("type") == "table")
    t("★★基本スペックは表で出る（本文は持たない）★★",
      [s for s in _det_rate["sections"]
       if s["title"] == "基本スペック"][0].get("body") is None)
    t("　表の見出しは「項目｜内容」",
      [s for s in _det_rate["sections"]
       if s["title"] == "基本スペック"][0]["tables"][0]["headers"]
      == ["項目", "内容"])
    t("　機種名と登場時期も表の行として出る",
      [r[0] for r in _rows_rate][:2] == ["機種名", "登場時期"])
    # ★★表の端より外に値の無い設定があれば、幅を書かない★★（2026-10-18・ssb1）
    #   ★本番の入口（build_detail）を通す★＝基本スペックの表と基本情報表の両方。
    _mat_gap = {"adopted": dict(_mat_rate["adopted"]),
                "setting_labels_seen": ["1", "2", "6"]}
    _mat_gap["adopted"]["payout_rate"] = {
        **IM, "value": {"2": "98.1%", "6": "110.3%"}, "sources": ["a", "b"]}
    _det_gap = build_detail("zzz_gap", "試験G", "2026-09-01", _mat_gap)
    t("★★設定1の値が無い表から『98.1%〜110.3%』の幅を書かない（基本スペック）★★",
      any(r[0] == "機械割" and PENDING_ITEM in r[1]
          for r in _spec_rows(_det_gap))
      and not any("98.1%〜110.3%" in r[1] for r in _spec_rows(_det_gap)))
    t("★★同じく基本情報表にも書かない★★",
      not any(r[0] == "機械割" for r in (_det_gap.get("factTable") or [])))
    t("　（対照）設定1も表にあれば幅を書く",
      any(r[0] == "機械割" and "97.0%〜109.4%" in r[1] for r in _spec_rows(
          build_detail("zzz_gap2", "試験G2", "2026-09-01",
                       {"adopted": dict(_mat_rate["adopted"]),
                        "setting_labels_seen": ["1", "2", "5", "6"]}))))

    # ★★載せているものを「載せていない」と書かない★★
    #   （2026-08-28・本番で発生／L転生王女と天才令嬢の魔法革命）
    #   ★本番と同じ形で通す★＝2AIの確定値は材料を集めたあとに足されるので、
    #   材料には**古い一覧が残ったまま**になる。その形を再現する。
    _MAT_UN = {
        "setting_labels_seen": ["1", "2", "3", "4", "5", "6"],
        # ★集めた時点の一覧（古い）★＝1件も採れていなかったときのもの
        "setting_labels_unconfirmed": ["1", "2", "3", "4", "5", "6"],
        "adopted": {"at_prob": {
            "value": {"1": "1/320.0", "2": "1/314.7", "3": "1/294.2",
                      "4": "1/276.9", "5": "1/260.0", "6": "1/246.4"},
            "sources": ["https://a.example/x", "https://b.example/y"],
            # ★2AIの印は手書きしない★（2026-08-29）
            #   ★印を名乗る行は、控えに実在することを求める守りを足した★ので、
            #   手書きの印は正しく断られる。ここは普通の採用値でよい。
            "basis": "INDEPENDENT_MULTI"}}}
    _d_un = build_detail("zzz_un", "試験U", "2026-10-05", _MAT_UN)
    _note_un = [tb["note"] for s in _d_un["sections"]
                if s.get("type") == "settei" and s["title"] == "設定示唆まとめ"
                for tb in s["tables"]]
    t("★★6段すべて載せている表に「掲載していません」と書かない★★"
      "／★本番で、載せているものを「載せていない」と書いていた★",
      _note_un and not any("掲載していません" in x for x in _note_un))
    # ★対照★＝本当に採れていない設定があれば、ちゃんと名前を出す
    _MAT_UN2 = {**_MAT_UN, "adopted": {"at_prob": {
        **_MAT_UN["adopted"]["at_prob"],
        "value": {"1": "1/320.0", "6": "1/246.4"}}}}
    _note_un2 = [tb["note"] for s in build_detail(
        "zzz_un2", "試験U2", "2026-10-05", _MAT_UN2)["sections"]
        if s.get("type") == "settei" and s["title"] == "設定示唆まとめ"
        for tb in s["tables"]]
    t("　（対照）採れていない設定は、名前を出して知らせる",
      any("設定2・設定3・設定4・設定5もありますが" in x for x in _note_un2))
    # ★ボーナス確率の表も同じ★（片方だけ直すと、もう片方で同じ嘘が出る）
    _MAT_BUN = {
        "setting_labels_seen": ["1", "2", "6"],
        # ★集めた時点の一覧（古い）★
        "setting_labels_unconfirmed": ["1", "2", "6"],
        "adopted": {"bonus_prob": {
            "value": {"1": {"big": "1/273.1", "reg": "1/439.8"},
                      "2": {"big": "1/270.8", "reg": "1/422.8"},
                      "6": {"big": "1/240.1", "reg": "1/364.1"}},
            "sources": ["https://a.example/x", "https://b.example/y"],
            "basis": "INDEPENDENT_MULTI"}}}
    _note_bun = [tb["note"] for s in build_detail(
        "zzz_bun", "試験B", "2026-10-05", _MAT_BUN)["sections"]
        if s.get("type") == "settei" and s["title"] == "設定示唆まとめ"
        for tb in s["tables"] if tb.get("label") == "ボーナス確率"]
    t("★★ボーナス確率の表でも、載せている設定を「載せていない」と書かない★★",
      _note_bun and not any("掲載していません" in x for x in _note_bun))
    _MAT_BUN2 = {**_MAT_BUN, "adopted": {"bonus_prob": {
        **_MAT_BUN["adopted"]["bonus_prob"],
        "value": {"1": {"big": "1/273.1", "reg": "1/439.8"}}}}}
    _note_bun2 = [tb["note"] for s in build_detail(
        "zzz_bun2", "試験B2", "2026-10-05", _MAT_BUN2)["sections"]
        if s.get("type") == "settei" and s["title"] == "設定示唆まとめ"
        for tb in s["tables"] if tb.get("label") == "ボーナス確率"]
    t("　（対照）ボーナス確率でも、採れていない設定は名前を出す",
      any("設定2・設定6もありますが" in x for x in _note_bun2))
    # ★古い一覧を名簿の代わりにしない★（2026-08-28・Codexの8回目の指摘5）
    _MAT_OLD = {"setting_labels_unconfirmed": ["1", "2", "6"],
                "adopted": dict(_MAT_UN["adopted"])}
    _raised = False
    try:
        build_detail("zzz_old", "試験O", "2026-10-05", _MAT_OLD)
    except ValueError as _e:
        _raised = "setting_labels_seen" in str(_e)
    t("★★名簿だけが欠けた材料は、古い一覧で代用せず止める★★"
      "／★項目をまたいだ一覧なので、この表に無い設定を少なく言う側に外れる★",
      _raised)
    _note_none = [tb["note"] for s in build_detail(
        "zzz_none", "試験N2", "2026-10-05",
        {"adopted": dict(_MAT_UN["adopted"])})["sections"]
        if s.get("type") == "settei" and s["title"] == "設定示唆まとめ"
        for tb in s["tables"]]
    t("　設定の名前をひとつも知らない材料では、注記を付けない"
      "（知らないものを『掲載していません』とは書かない）",
      _note_none and not any("掲載していません" in x for x in _note_none))

    # ★★本番の入口は build_detail に machine_row を渡す★★（2026-10-04・Codex review221 の13）
    import tempfile as _tf_mr
    import shutil as _sh_mr
    _tmp_mr = _tf_mr.mkdtemp(prefix="mrwire_")
    try:
        for _rel, _fn in MACHINE_ROW_WIRING:
            _dst = os.path.join(_tmp_mr, _rel)
            os.makedirs(os.path.dirname(_dst), exist_ok=True)
            _src = open(os.path.join(BASE, _rel), encoding="utf-8").read()
            open(_dst, "w", encoding="utf-8").write(
                _src.replace("machine_row=machine)", ")").replace("\n                              machine_row=machine)", ")"))
        _forgot = machine_row_wiring_problems(_tmp_mr)
    finally:
        _sh_mr.rmtree(_tmp_mr, ignore_errors=True)
    t("★★渡し忘れた写しでは、4か所とも見つける★★（見つからない側だけ試すと、探す処理を消しても緑）",
      len([x for x in _forgot if "machine_row がありません" in x]) == 4)
    t("★★本番の入口4か所が build_detail に machine_row を渡している★★"
      "（渡し忘れると、その入口の記事だけ狙い目が永久に未確認）",
      machine_row_wiring_problems() == [])
    _mr = {"checker": {"unit": "G", "modes": [{"key": "normal", "label": "通常"}],
                       "normal": {"ceiling": 900, "caution": 300, "good": 400, "excellent": 600}},
           "publication_policy": "page-decision/v1"}
    _dmr = build_detail("zzz_mr", "試験M", "2026-10", {"adopted": {}}, machine_row=_mr)
    _sec_mr = [x for x in _dmr["sections"] if x["title"] == "当サイトの狙い目"]
    t("★★線がそろった機種行を渡すと、狙い目の欄・箱・指紋ができる★★",
      _sec_mr and _sec_mr[0]["body"] == ["狙い目は、通常400G〜です。"]
      and _dmr["summaryBoxes"] == [{"label": "狙い目", "value": "通常400G〜", "role": "target"}]
      and bool(_dmr.get("targetProjection")))
    _dno = build_detail("zzz_mr", "試験M", "2026-10", {"adopted": {}}, machine_row=None)
    t("　機種行が無ければ今までどおり（未確認・空・指紋なし）",
      _dno["summaryBoxes"] == [] and "targetProjection" not in _dno
      and [x for x in _dno["sections"] if x["title"] == "当サイトの狙い目"][0]["body"] == [PENDING_TEXT])
    ng = [n for n, ok in results if not ok]
    print(f"{nl}{len(results) - len(ng)}/{len(results)} 合格")
    if ng:
        print("失敗:", ng)
    return 1 if ng else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--slug")
    ap.add_argument("--name")
    ap.add_argument("--maker")
    ap.add_argument("--official-url", dest="official_url")
    ap.add_argument("--release", default="")
    ap.add_argument("--material", help="spec_lookup の結果を書いたJSON")
    ap.add_argument("--apply", action="store_true", help="実際に書き込む（既定は dry-run）")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not (args.name and args.maker and args.official_url):
        ap.print_help()
        return 0
    slug = args.slug or slug_from_url(args.official_url)
    material = _sj.read_json(args.material, expect=dict) if args.material else {"adopted": {}}
    machine = build_machine(slug, args.name, args.maker, args.official_url,
                            args.release, material)
    detail = build_detail(slug, args.name, args.release, material, machine_row=machine)
    print("（下見だけです。この口からは公開しません）")
    print(json.dumps({"machine": machine, "detail": detail},
                     ensure_ascii=False, indent=1)[:2600])
    if args.apply:
        # ★★控えを通らない書き込み口を残さない★★（2026-08-24・Codexの8回目）
        #   ★この口は `confirmed_values.merge_into()` を通らなかった★ので、
        #   材料に2AIの印が最初から無ければ、**控えが消えていても**
        #   確定値を抜いた記事を書けた。
        #   ＝無人タスクの経路だけ塞いでも、手元の口が開いていれば同じこと。
        print(chr(10)
              + "★この口からは公開しません★"
              + chr(10)
              + "新台の公開は python scripts/add_machine_run.py を使います"
              + chr(10)
              + "（控えの読み込み・2AIの確定値の取り込み・"
              + "公開前の関所を通ります）")
        return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BuildError as e:
        print(f"★{e}★")
        raise SystemExit(1)
    except _sj.SafeJsonError as e:
        print(f"★入力データが読めません: {e}★")
        raise SystemExit(1)
    except Exception as e:
        print(f"★想定外の失敗 {type(e).__name__}: {e}★")
        raise SystemExit(1)
