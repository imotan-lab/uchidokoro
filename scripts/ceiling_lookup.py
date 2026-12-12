"""ceiling_lookup.py — 天井を「一式」で採る（値だけ先に載せない）。

★なぜ一式か（2026-07-31・Codexの助言／自分でも妥当と判断）★
  天井は数字だけでは使えない。同じ「1200G」でも、
  何を数えた1200Gなのか（通常時／AT間／液晶G数）で別の事実になる。
  実際、東京喰種で CZ間600G（液晶G数）と AT間1200G（メニュー画面）を
  取り違える事故が起きている。

  そこで **値・数える対象・恩恵** がそろって初めて1つの事実として採る。
  1つでも欠けたら**採らない**（値だけ先に載せない）。

★2つのサイトで書き方が違う（実データで確認）★
  P-WORLD       … 文章。「通常時を最大1200G消化するとゲーム数天井に到達し、ATに当選する。」
  ちょんぼりすた … 表。「天井G数 → 1200G」「恩恵 → AT当選」
  どちらの形からも同じ形に落とす。

★採用の条件★
  独立2出典で **値・種類・恩恵がすべて一致** したときだけ採用。
  1つでも違えば採らず、「第三の出典が要る」として返す。

使い方:
    python scripts/ceiling_lookup.py --name "Lすーぱぁびん娘" \\
        --url https://www.p-world.co.jp/machine/database/10496 \\
        --url https://chonborista.com/slot/belko-slot/260918/
    python scripts/ceiling_lookup.py --selftest
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import sys
import unicodedata

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "scripts"))

import adoption_basis as _ab         # noqa: E402
import html_tables as _ht             # noqa: E402
import model_code_lookup as _mc       # noqa: E402
import new_machine_watch as _w        # noqa: E402
import fetched_page as _fp
import user_area as _ua              # noqa: E402
import spec_lookup as _sl             # noqa: E402

# 天井の種類。★数える対象が違えば別の事実★
KINDS = {
    "GAME": {"jp": "ゲーム数天井", "unit": "G"},
    "CYCLE": {"jp": "周期天井", "unit": "周期"},
    "POINT": {"jp": "ポイント天井", "unit": "pt"},
    # ★スルー天井★（2026-08-06。両名鑑が書いているのに拾えていなかった）
    #   ★数え方の取り違えに注意★＝「N回目で確定」は (N-1) スルー。
    #   採るのは**スルー回数**（うちどころの checker.suruMax と同じ数え方）。
    "THROUGH": {"jp": "スルー天井", "unit": "スルー"},
}

# ★出典自身が「通常時の天井」と書いている文★（2026-08-06・Codex138回目）
#   実データで確認した2つの形。**表からの最大値算出はしない**
#   （「表がモードを網羅している」ことを機械では証明できず、
#     取りこぼした行にもっと深い天井があると**浅い天井を載せてしまう**）。
#   例1「…の天井は通常時1000G+αで、到達時はST「…」に当選」
#   例2「通常時を最大999G+α消化で天井到達。到達後はボーナスに当選する」
_SENT_EXPLICIT_A = re.compile(
    r"天井は(?P<phase>通常時)\s*(?P<amount>\d{2,5})\s*G(?P<plus>\s*\+\s*α)?"
    r"で[、,]?\s*到達(?:時|後)は[、,]?\s*(?P<benefit>[^。]{1,26}?)に当選")
#   ★数え方の但し書き（液晶G数など）は括弧で挟まる★（2026-08-06・実データ）
#     「通常時を最大1000G+α消化(液晶G数)で天井到達。」の形。
#     ★但し書きは「数える対象」として残す★（捨てると別の数え方と混ざる）
_SENT_EXPLICIT_B = re.compile(
    r"(?P<phase>通常時)を?最大\s*(?P<amount>\d{2,5})\s*G(?P<plus>\s*\+\s*α)?"
    r"\s*消化(?:\s*[(（](?P<note>[^)）]{1,14})[)）])?で天井到達。"
    r"\s*到達(?:後|時)は(?P<benefit>[^。]{1,26}?)に当選")
#   例3「通常時を最大1000G+α消化でボーナスに当選」（天井到達の語が無い形）
_SENT_EXPLICIT_C = re.compile(
    r"(?P<phase>通常時|AT間|CZ間|ボーナス間)を?最大\s*(?P<amount>\d{2,5})\s*G"
    r"(?P<plus>\s*\+\s*α)?\s*消化(?:\s*[(（](?P<note>[^)）]{1,14})[)）])?"
    r"で(?P<benefit>[^。、]{1,26}?)に当選")
# ★条件つきの天井（設定変更後・上位ST後など）★
#   ★通常時の天井と混ぜない★＝別の主張として持つ。恩恵は書いていないことが
#   多いので、そのままでは採用されない（＝勝手に「ボーナス」と決めない）。
_SENT_AFTER = re.compile(
    # ★条件語の並び（「設定変更後や上位ST後」）は「は」をまたがない★（review389 の2＝2つ目の「は」まで条件に取り込み、
    #   後ろの条件の値を前の条件にも付けた）
    #   ★数字もまたがない★（review390 の2＝「設定変更後600G、上位ST後は」を丸ごと条件に取り込んだ）
    #   ★★条件語どうしは「や・、と」などで明示的に並ぶ形だけ★★（2026-12-12・Codex review397 の1＝「設定変更後を除き、上位ST後は」を
    #   2つの条件として取り込み、上位ST後の値を設定変更後にも付けた）＝間に挟んでよい字を1つずつ禁じるのをやめ、許す形を先に決めた
    #   ★条件語のあとの「後・時」は必須★（review402 の3＝「上位STは40Gから20Gに短縮」の上位STそのものの長さを、上位ST後の天井にした）
    #   ★「時」を認めるのは設定変更だけ★（review408 の2＝「上位ST時は40Gから20Gに短縮」は上位STの最中の話）
    r"(?P<events>(?:設定変更(?:後|時)|(?:上位ST|上位AT|有利区間リセット)後)"
    r"(?:\s*(?:や|・|、|,|と|及び|および|または|又は)\s*(?:設定変更(?:後|時)|(?:上位ST|上位AT|有利区間リセット)後))*)[\s、,]*"
    # ★「は」から「に短縮」までを丸ごと取り、数の採り方は _after_amount が決める★（2026-12-12・Codex review386 の1・387 の1・388 の2）＝
    #   正規表現で「どの数か」を決めると、直すたびに別の言い回しで短縮前の値や前兆のG数を拾った。
    #   ★別の条件（上位STなど）の話をまたがない★（またぐと後ろの条件の天井を前の条件のものにする）
    r"は(?P<body>(?:(?!設定変更|上位ST|上位AT|有利区間リセット)[^。]){0,40}?)に短縮")
# 短縮の文の中の「数G（+α）（但し書き）」＝★数は桁区切りも1桁も含めて丸ごと数える★（review389 の3＝「前兆5G」を数え落とし、「1,500G」の500Gだけを拾った）
_AFTER_AMOUNT = re.compile(r"(?<![\d,.])(?P<amount>\d{1,3}(?:,\d{3})+|\d+)\s*G(?P<plus>\s*\+\s*α)?"
                           r"(?:\s*\((?P<note>[^()]{1,12})\))?")


def _after_amount(body: str):
    """★短縮後の値がはっきり1つに決まるときだけ、その「数G」を返す（決まらなければ None）★（2026-12-12・Codex review386〜389）

    決まる形は2つだけ＝①数Gが1つで、そのすぐあとが「に短縮」（あいだに何も挟まない）
    ②「◯G（但し書き）から（、）△G」に続けて「に短縮」（△を採る）。
    ★それ以外（「500G＋前兆32G」「100G浅くなり、500G」「100G浅い値に短縮」「600Gから大幅に短縮」）は数を選ばない★
    ＝機械が「どの数が天井か」を推し量らない。採れなかった天井は、朝の点検（STEP 1-T）で2AIが原文を読む。
    """
    ms = list(_AFTER_AMOUNT.finditer(body))
    if len(ms) == 1:
        m = ms[0]
    elif len(ms) == 2 and re.fullmatch(r"\s*から[、,\s]*", body[ms[0].end():ms[1].start()]):
        m = ms[1]
        #   ★短縮前の数の但し書きが2語（液晶・実）でなければ数を選ばない★（review408 の1＝「1,500G（モードAの天井）から、1,000G」）
        if ms[0].group("note") and _counter_word(_count_note_of(ms[0].group("note"))) not in ("液晶ゲーム数", "実ゲーム数"):
            return None
    else:
        return None
    # ★数の前に書いてよいのは「天井が」「通常時の天井が」の形だけ★（2026-12-12・Codex review395 の2＝
    #   「前兆が32G」「待ち時間は32G」「待ち時間が32G」「500～600G」と、数の前の言葉を1つずつ見張るたびに別の言い回しで抜けた
    #   ＝許す形を先に決める。数のすぐ後ろの括弧〈「500G（前兆は10～32G）」〉は但し書きなので見ない）
    if not _AFTER_LEAD.fullmatch(body[:ms[0].start()]):
        return None
    if body[m.end():].strip():
        return None                       # ★数と「に短縮」のあいだに何か挟まる＝短縮後の値と決められない★
    if not 2 <= len(m.group("amount").replace(",", "")) <= 5:
        return None
    return m


_AFTER_EVENTS = ("設定変更", "上位ST", "上位AT", "有利区間リセット")
# ★但し書きが2語でない天井の問いに添える案内★（2026-12-12・Codex review401〜403）＝括弧が適用の条件（設定変更時のみ など）のとき、
#   ceiling に条件を書き足しても記事には条件が出ない（review402 の1）。reset#… に記録したら、ceiling の候補は読み違いとして控えないと
#   答え済みにならず翌晩また聞かれる（review403 の2）
CONDITION_NOTE_HINT = ("（但し書きが数え方か・目安か・適用の条件かを、原文を読んで決めて記録してください。"
                       "★設定変更時・上位ST後などの適用の条件なら、通常の天井（ceiling）としては記録しないでください★"
                       "＝ceiling に条件を書き足しても記事には条件が出ません。"
                       "★設定変更後だけが条件の天井は reset#… の項目（kind CEILING_SHORTENED）で記録してください★。"
                       "★モード・上位STなど、設定変更後のほかにも条件が付く天井は、どの項目にも記録しないでください★"
                       "（記事にその条件を出せる欄がありません）。"
                       "どちらの場合も★条件つきの候補は ceiling_dismiss.py --apply で控えてください★（控えないと翌晩また聞かれます）。"
                       "★通常の天井の候補（機械が採った天井を含む）は ceiling の項目名で記録してください★（記録しないと答え済みになりません）"
                       "）")
# 短縮の文で、数の前に書いてよい言葉（「天井が」「通常時の天井が」「天井ゲーム数が」・何も無い）
#   ★読点は許す★（review396 の1＝「設定変更後は、天井が500Gに短縮」が落ちた）
_AFTER_LEAD = re.compile(r"[\s、,]*(?:(?:通常時の?)?天井(?:ゲーム数|G数)?[\s、,]*(?:が|を)?)?[\s、,]*")

# 文章から採る形（★許可した言い回しだけ★・禁止語を並べる方式は必ず抜ける）
_SENT_GAME = re.compile(
    r"(?P<counted>[^。、]{0,14}?)を?最大\s*(?P<amount>\d{2,5})\s*G\s*消化すると"
    r"[^。]{0,20}?天井に到達し[、,]?\s*(?P<benefit>[^。]{1,24}?)に当選")
_SENT_CYCLE = re.compile(
    r"(?P<counted>[^。、]{0,20}?)が?最大\s*(?P<amount>\d{1,3})\s*周期に到達すると"
    r"[^。]{0,16}?天井となり[、,]?\s*(?P<benefit>[^。]{1,24}?)に当選")
# ★スルー天井の言い回し★（許可した形だけ・実データから起こした）
#   P-WORLD:「CZでAT非当選が最大6回続くと天井到達。到達時は次回(最大7回目)のCZでATに当選する。」
_SENT_THROUGH = re.compile(
    r"(?P<counted>[^。、]{0,16}?)で(?P<miss>[^。、]{0,10}?非当選)が?最大\s*"
    r"(?P<amount>\d{1,2})\s*回続くと[^。]{0,12}?天井")
#   「N回目で必ず当たる」形は (N-1) スルーとして採る
#   ★2026-08-06・Codex123回目★
#     以前は「当選」だけで一致していたので、
#       ・CZ7回目でもAT非当選（＝逆の意味）
#       ・7回目のCZでATに当選した（＝ある人の実績）
#       ・CZ7回目のスルーで天井（＝7スルー。N-1ではない）
#     まで6スルーとして採っていた（自分で再現した）。
#     いまは「必ず／濃厚／確定」の保証表現があり、
#     打ち消し（非当選・しなかった）と「N回目のスルー」を含まない形だけ。
#   ★★保証の言葉は「その回目」に付いていること★★（2026-09-26・台帳#716）
#     ★実データで誤読した★＝DMMの
#     「当選契機 1Gレンチャンス成功4回目・8回目など ※8回目は当選濃厚」から
#     「4回目」＋（14字以内の）「濃厚」で一致し、★3スルーの天井として記事に出た★。
#     保証（濃厚）が付いているのは**8回目**で、4回目ではない。
#     しかも「など」が示すとおり、これは天井ではなく**当選契機の並び**。
#     → 拾った「N回目」と保証の言葉のあいだに★別の「M回目」があれば採らない★
#       （どちらに付く保証か機械には決められない＝2AIの領分）。
_SENT_THROUGH_NTH = re.compile(
    r"(?P<counted>[^。、]{0,16}?)の?(?P<nth>\d{1,2})\s*回目"
    r"(?![^。]{0,6}?スルー)"
    r"(?:は天井|(?:(?!\d\s*回目)[^。]){0,14}?(?:必ず|確定|濃厚))")
#   「Nスルー後（に）M回目」形＝そのままNスルー
#     例:「関所チャレンジ6スルー後、7回目の関所チャレンジで勝率が100%となる。」
_SENT_THROUGH_AFTER = re.compile(
    r"(?P<counted>[^。、]{0,20}?)(?P<amount>\d{1,2})\s*スルー後[^。]{0,12}?"
    r"(?P<nth>\d{1,2})\s*回目")
# ★打ち消しが混じる文は採らない★
#   ★一致した部分だけでなく、その文の最後まで見る★（Codex124回目。
#     「CZ7回目は天井ではない」は一致が『天井』で終わるため素通りしていた）
#   ★「非当選」は打ち消しではない★（2026-08-06・自分の試験で気づいた）
#     「CZでAT非当選が最大6回続くと天井」は**正しい天井の説明**。
#     これを打ち消し扱いにしたら、正しい文まで捨てて出典が1つに減った。
_NEGATED = re.compile(r"しなかった|とは限らない|ではない|ではありません|"
                      r"天井では|外れ(?!値)")
# 「N回目で当たる」形にだけ効く打ち消し（当選の否定）
_NEGATED_NTH = re.compile(r"非当選|しなかった|とは限らない|ではない|ではありません")


def _sentence_at(text: str, pos: int) -> str:
    """その位置を含む1文を返す（否定語を文の最後まで見るため）。"""
    start = text.rfind("。", 0, pos) + 1
    end = text.find("。", pos)
    return text[start:(len(text) if end < 0 else end + 1)]

# 表から採る形（見出しと値が交互に並ぶ）
_TABLE_LABELS = {"GAME": ("天井G数", "天井ゲーム数"), "CYCLE": ("天井周期", "周期天井")}
# ★「天井条件／天井恩恵」の形★（2026-08-06。DMMぱちタウンの実ページ）
#   値は「通常時999G+α消化」のように**場面と数がひと続き**で書かれる。
_COND_LABELS = ("天井条件", "天井到達条件", "天井突入条件")
# 値の後ろに付く「※設定変更後は…に短縮」の但し書き（★短縮の話だけ切り離す★）
_COND_NOTE = re.compile(r"[※*]\s*[^※*]{0,60}?短縮[^※*]{0,20}$")
_COND_VALUE = re.compile(
    r"^(?:最大)?\s*(?P<phase>通常時|AT間|ボーナス間|CZ間|有利区間)?を?\s*"
    r"(?:最大)?\s*(?P<amount>\d{2,5})\s*G(?P<plus>\s*\+\s*α)?"
    r"(?:\s*[(（](?P<note>[^)）]{1,14})[)）])?\s*(?:消化)?$")
_BENEFIT_LABELS = ("恩恵", "天井恩恵")

# 恩恵として認める形（★文にせず短い語だけ★）
#   ★長音符「ー」が抜けていた★（2026-08-06に自分の試験で発覚）
#     いちばん多い恩恵「ボーナス」が丸ごと弾かれ、**天井が採れない原因**に
#     なっていた（ァ-ヶ に U+30FC は入らない）。「々」「〜」も足す。
_BENEFIT_OK = re.compile(r"^[ぁ-んァ-ヶーｰ々〜～一-龥A-Za-z0-9「」・＋+/ 　]{2,24}$")


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", " ".join(str(s or "").split()))


# 恩恵の言い方をそろえる。★意味を変えない範囲だけ★
#   「AT」と「AT当選」は同じことを言っている（片方は動詞が省かれているだけ）。
#   ★「約50%」と「50%以上」のような意味の幅が違うものは揃えない★
#   （それは spec_lookup の phrasing_not_equal が担当）。
# 「当選」は動詞が省かれているだけなので落としてよい。
#   ★「濃厚」「確定」は落とさない★（確からしさが変わる・Codex指摘、実際に再現した）
_BENEFIT_PLAIN = ("に当選", "当選", "に突入", "突入")
# 確からしさ。★これが違えば別の事実として扱う★
_CERTAINTY = (("濃厚", "LIKELY"), ("確定", "GUARANTEED"))


# ★英語表記とカタカナ表記の差だけをそろえる★（2026-08-03・Codex59回目）
#   P-WORLD「夢娘 ドリムス CHANCE」↔ちょんぼりすた「夢娘チャンス」の
#   英語部分。CZ名の同値化（cz_lookup）と同じ考え方で、意味の同じ
#   固定語だけを対応させる。
_ENG_KANA = (("CHANCE", "チャンス"), ("CHALLENGE", "チャレンジ"),
             ("BONUS", "ボーナス"), ("TIME", "タイム"))


def split_benefit(text: str):
    """恩恵を「何が起きるか」と「どのくらい確かか」に分ける。

    ★『CZ当選濃厚』と『CZ当選』を同じにしない★
      濃厚は確定ではない。以前は両方 `CZ` にしていたため、
      **確からしさの違う出典どうしを一致とみなしていた**（実際に再現）。

    ★かっこ・空白・英語表記の差はそろえる★（2026-08-03・Codex59回目）
      P-WORLDは「AT+「 夢娘 ドリムス CHANCE」」のようにかっこと空白と
      ふりがなを挟む。かっこ・空白・英語↔カタカナは機械的にそろえる
      （ふりがな部分＝ドリムスは機械では判定できないので、
      benefit_aliases（機種名つきの検証済み対応表）が担当する）。
    """
    t = _norm(text).strip("。、,. ")
    for q in "「」『』“”\"'":
        t = t.replace(q, "")
    t = t.replace(" ", "").replace("　", "")
    for eng, kana in _ENG_KANA:
        t = re.sub(eng, kana, t, flags=re.I)
    cert = "PLAIN"
    for word, name in _CERTAINTY:
        if word in t:
            cert = name
            t = t.replace(word, "")
            break
    for suf in _BENEFIT_PLAIN:
        if t.endswith(suf) and len(t) > len(suf):
            t = t[: -len(suf)]
            break
    return t.strip("　 "), cert


def _benefit_alias(benefit: str, official_name: str) -> str:
    """★検証済みの恩恵名の対応表★（2026-08-03・Codex59回目）

    実ページで「同じ天井の恩恵」と確認できた組だけを
    collection-rules.json の benefit_aliases に機種名つきで登録し、
    片方の書き方（a）へ寄せる。登録が無ければそのまま返す。
    """
    try:
        rules = _sl.load_rules()
    except Exception:                     # noqa: BLE001
        return benefit
    for p in (rules.get("benefit_aliases") or {}).get("pairs") or []:
        if official_name not in (p.get("machines") or []):
            continue
        if benefit in (p.get("a"), p.get("b")):
            return p.get("a")
    return benefit


def normalize_benefit(text: str) -> str:
    """後方互換：恩恵の中身だけを返す（確からしさは split_benefit で取る）。"""
    return split_benefit(text)[0]


def normalize_counted(text):
    """数える対象をそろえる（見出しの飾りを落とす）。"""
    if not text:
        return None
    t = _norm(text)
    for mark in ("▼", "■", "●", "◆"):
        if mark in t:
            t = t.rsplit(mark, 1)[-1]
    # 「ゲーム数天井 通常時」のように見出しが残ることがあるので、天井の語を落とす
    t = re.sub(r"^(ゲーム数天井|周期天井|ポイント天井)\s*", "", t.strip())
    return t.strip() or None


# ★読者の書き込みは事実として採らない★（2026-08-06・自分の試験で気づいた）
#   P-WORLDの機種ページは下の方に掲示板があり、そこにも天井の話が出る。
#   書き込みは推測や間違いを含むので、ここから先は読まない。
# ★実データの見出しをそのまま足す★（2026-08-13・依頼175）
#   「口コミ」だけの行を探していたが、実際の見出しは
#   「ユーザー口コミ・評価詳細」（DMM）／「導入前評価」「COMMENTS & REVIEW」
#   （ちょんぼりすた）で、**一度も切れていなかった**。
#   ★P-WORLDのAI要約欄は行で切らない★＝「最近の投稿をもとにAIがまとめた内容を
#     表示しています」の断り書きより**前**に要約本文が置かれている恐れがあるため、
#     行単位で切ると安全側にならない。P-WORLDの扱いは台帳へ回す。
def _user_area_words():
    """★投稿欄を指す語は user_area が正本★（2026-08-24・Codexの14回目）

    ★別々に持っていたので、片方だけが知っている語ができた★＝
      「掲示板」の中の表が、取ってくる関門を素通りした。
    """
    import user_area as _ua_words
    return _ua_words.USER_AREA_WORDS


_USER_AREA = ("掲示板", "口コミ", "みんなの感想", "コメント一覧",
              "ユーザー口コミ・評価詳細", "導入前評価", "COMMENTS & REVIEW",
              "ユーザー評価", "コメント&評価", "コメントや評価を投稿")


def cut_user_area(text: str) -> str:
    """掲示板より前だけを返す（＝サイト側が書いた部分だけ）。"""
    # ★同じ語がページ上部の目次にも出る★（2026-08-06・実データで確認）
    #   いちばん最初で切ると本文ごと落ちる。**最後に出てきた場所**で切る。
    # ★語ごとの「最後」を集めて最小を取るのは誤り★（Codex123回目）
    #   目次に「掲示板 / 口コミ」が並ぶと、口コミの最後＝目次の位置になり、
    #   そこで切って**本文ごと落ちる**。
    #   いちばん後ろに現れた見出しを1つだけ選ぶ。
    last = -1
    for w in _user_area_words():
        for m in re.finditer(rf"(?m)^\s*{re.escape(w)}\s*$", text):
            last = max(last, m.start())
    return text if last < 0 else text[:last]


# ★CZらしい名前★（「〇〇チャレンジ」「〇〇チャンス」など）
_CZ_NAME = re.compile(
    r"([一-龥ぁ-んァ-ヶA-Za-z0-9]{2,12}(?:チャレンジ|チャンス|バトル|ゾーン|RUSH))")


def through_counted(raw: str):
    """スルー天井の「何を数えるか」を返す（★決まらなければ None★）。

    ★書いてある名前をそのまま残す★（2026-08-06・Codex123回目）
      「CZ」と「関所チャレンジ」を勝手に同じ物にすると、別のCZと
      取り違える。名前は残しておき、**同じ物だと確かめられた時だけ**
      呼び出し側（compare）で寄せる。
    """
    t = _norm(raw)
    m = _CZ_NAME.search(t)
    if m:
        return m.group(1)
    if "CZ" in t or "ＣＺ" in t:
        return "CZ"
    if "ボーナス" in t:
        return "ボーナス"
    return None


def explicit_ceilings(text: str) -> list:
    """★出典自身が「通常時の天井」と書いた文だけ★を採る（Codex138回目）。

    表からモード別の値を集めて最大を計算する、はやらない。
    「その表がモードを網羅している」ことを機械では確かめられず、
    読み落とした行にもっと深い天井があると**浅い天井を載せてしまう**。
    """
    t = _norm(cut_user_area(text))
    out = []
    for rx in (_SENT_EXPLICIT_A, _SENT_EXPLICIT_B, _SENT_EXPLICIT_C):
        for m in rx.finditer(t):
            benefit = m.group("benefit").strip()
            if not _BENEFIT_OK.match(benefit):
                continue
            if _NEGATED.search(_sentence_at(t, m.start())):
                continue
            note = (m.groupdict().get("note") or "").strip()
            out.append(_atom("GAME", int(m.group("amount")), "G",
                             role="EXPLICIT_CEILING", phase=m.group("phase"),
                             counted=m.group("phase"), count_note=note,
                             plus_alpha=bool(m.group("plus")),
                             benefit=split_benefit(benefit)[0],
                             certainty=split_benefit(benefit)[1],
                             raw=m.group(0)[:120]))
    return out


def conditional_ceilings(text: str) -> list:
    """★条件つきの天井★（設定変更後・上位ST後など）を、別の主張として採る。

    ★通常時の天井と混ぜない★（2026-08-06・Codex138回目）
      「設定変更後」と「上位ST後」は同じ600Gでも**別の条件**。
      恩恵は書かれていないことが多いので、勝手に「ボーナス」と決めない
      （＝恩恵が取れないものは、この先の採用に進まない）。
    """
    t = _norm(cut_user_area(text))
    out = []
    for m in _SENT_AFTER.finditer(t):
        if _NEGATED.search(_sentence_at(t, m.start())):
            continue
        # ★同じ区切り（。、）の中で、手前に別の条件語があれば数を選ばない★（2026-12-12・Codex review398 の1＝
        #   「設定変更後かつ上位ST後は」を途中の「上位ST後は」から読み、設定変更後という条件を落とした）
        _pre = re.split(r"[。、,]", t[:m.start()])[-1]
        if any(e in _pre for e in _AFTER_EVENTS):
            continue
        #   ★手前の文が接続語（と読点・空白）で終わる＝前の何かとつながっている★（review399 の1・400 の1・401 の1＝
        #   「設定変更後、かつ上位ST後は」「設定変更後、かつ、上位ST後は」「設定変更後で、かつ、上位ST後は」。
        #   区切りを1つずつ見ると、読点の置き方を変えるたびに抜けた＝手前の文の終わりだけを見る）
        if re.search(r"(?:かつ|且つ|および|及び|ならびに|並びに)[\s、,]*$", t[:m.start()].rsplit("。", 1)[-1]):
            continue
        # ★「に短縮」のあとは肯定の形だけ★（2026-12-12・Codex review405 の3・406 の2＝「短縮されることはありません」「短縮されない」
        #   「短縮せず」と、打ち消しの語を1つずつ足すたびに別の言い方で抜けた＝許す形を先に決める）
        #   ★文の終わり（。か本文の終わり）まで肯定の形だけ★（review407 の1・2＝「短縮<br>されない」「短縮、ただしモードAのみ」）
        if not re.match(r"(?:されます|されました|される|された|します|しました|する|した)?[）)\s]*(?:。|$)", t[m.end():]):
            continue
        am = _after_amount(m.group("body"))
        if am is None:
            continue                      # ★短縮後の値が1つに決まらない＝数を選ばない★
        evs = [e for e in _AFTER_EVENTS if e in m.group("events")]
        for ev in evs:                    # ★条件ごとに別の1件にする★
            out.append(_atom("GAME", int(am.group("amount").replace(",", "")), "G",
                             role="CONDITIONAL", phase="通常時",
                             after_event=ev, counted="通常時",
                             count_note=_count_note_of(am.group("note")),   # ★2語の別名だけ残す★（エージェントの指摘＝「(目安)」で票が割れた）
                             plus_alpha=bool(am.group("plus")),
                             raw=m.group(0)[:120],
                             # ★原文の1文まるごと★（2026-12-12・Codex review408 の1＝「モードA限定で、設定変更後は…」の手前の限定は
                             #   機械には読み分けられない〈改行が空白になり見出しとつながる〉ので、2AIへの問いに文を載せて2AIが読む）
                             # ★1つ前の文も添える★（review411 の1＝「CZの継続ゲーム数について。設定変更後は…20Gに短縮。」の話題は前の文にある）
                             sentence=(_sentence_at(t, max(0, t.rfind("。", 0, m.start())))
                                       if t.rfind("。", 0, m.start()) > 0 else "")[-120:]
                                      + _sentence_at(t, m.start())[:240]))
    return out


def from_sentences(text: str) -> list:
    """文章から天井を採る（P-WORLD の形）。★掲示板は読まない★"""
    text = cut_user_area(text)
    out = explicit_ceilings(text) + conditional_ceilings(text)
    for rx, kind in ((_SENT_GAME, "GAME"), (_SENT_CYCLE, "CYCLE")):
        for m in rx.finditer(_norm(text)):
            benefit = m.group("benefit").strip()
            counted = m.group("counted").strip() or None
            if not _BENEFIT_OK.match(benefit):
                continue
            # ★役割を必ず入れる★（2026-08-06。役割を鍵に入れた結果、
            #   同じ「通常時1200G」でも表から採った票と文から採った票が
            #   別物になり、**採れていた天井が採れなくなった**）
            out.append(_atom(kind, int(m.group("amount")),
                             KINDS[kind]["unit"], role="EXPLICIT_CEILING",
                             phase=normalize_counted(counted),
                             counted=normalize_counted(counted),
                             benefit=split_benefit(benefit)[0],
                             certainty=split_benefit(benefit)[1],
                             raw=m.group(0)[:120]))
    # ★スルー天井★（恩恵は同じ文に無いことが多いので、別に集める）
    #   ★「N回目で確定」は (N-1) スルー★（数え方を取り違えない）
    t = _norm(text)
    for m in _SENT_THROUGH.finditer(t):
        if _NEGATED.search(_sentence_at(t, m.start())):
            continue
        if through_counted(m.group(0)) is None:
            continue                      # 何を数えるか決まらない票は使わない
        out.append({"kind": "THROUGH", "amount": int(m.group("amount")),
                    "unit": KINDS["THROUGH"]["unit"],
                    "counted": through_counted(m.group(0)),
                    "benefit": "", "certainty": "",
                    "raw": m.group(0)[:120]})
    for m in _SENT_THROUGH_AFTER.finditer(t):
        amount, nth = int(m.group("amount")), int(m.group("nth"))
        # ★数え方が食い違う文は採らない★（Nスルー後は N+1 回目のはず）
        if nth != amount + 1 or amount < 1 or amount > 20:
            continue
        if _NEGATED.search(_sentence_at(t, m.start())):
            continue
        counted = through_counted(m.group(0))
        if counted is None:
            continue
        out.append({"kind": "THROUGH", "amount": amount,
                    "unit": KINDS["THROUGH"]["unit"], "counted": counted,
                    "benefit": "", "certainty": "", "raw": m.group(0)[:120]})
    for m in _SENT_THROUGH_NTH.finditer(t):
        nth = int(m.group("nth"))
        if nth < 2 or nth > 20:
            continue
        if _NEGATED_NTH.search(_sentence_at(t, m.start())):
            continue
        if through_counted(m.group(0)) is None:
            continue
        out.append({"kind": "THROUGH", "amount": nth - 1,
                    "unit": KINDS["THROUGH"]["unit"],
                    "counted": through_counted(m.group(0)),
                    "benefit": "", "certainty": "",
                    "raw": m.group(0)[:120]})
    return out


def from_table(html: str) -> list:
    """表から天井を採る（ちょんぼりすたの形・★表1区画ずつ★）。

    ★値と恩恵は同じ表の中だけで結びつける★（2026-08-03・Codex59回目）
      平らな行読み＋「後ろ6行の恩恵」は、隣の区画（フリーズ等）の
      恩恵を天井の値に結合できた（合成HTMLで成立）。
      実在形は1つの表に「天井G数|1200G」「恩恵|AT+夢娘チャンス」が
      並ぶ（ちょんぼりすた実ページで確認）ので、表単位で閉じて読む。
    """
    out = []
    for tb in _ht.tables(html):
        if tb.get("has_span"):
            continue          # ★多段見出し（rowspan/colspan）は列がずれる＝不採用★
        for kind, labels in _TABLE_LABELS.items():
            val = _norm(_ht.value_of(tb["pairs"], labels))
            m = re.match(r"^(\d{1,5})\s*" + KINDS[kind]["unit"] + r"$", val)
            if not m:
                continue
            benefit = _norm(_ht.value_of(tb["pairs"], _BENEFIT_LABELS))
            if not (benefit and _BENEFIT_OK.match(benefit)):
                continue        # ★恩恵が取れなければ採らない（値だけ載せない）★
            # ★表題に「何を数えるか」があれば捨てない★（2026-08-03・
            #   Codex61回目。常に counted=None だと「AT間天井」の表が
            #   条件なし票になり、別出典の「通常時」へ寄せられて
            #   条件の違う天井を一致にできた。
            #   「AT天井」のATは恩恵の意味なので、〜間・通常時だけ読む）
            _cm = re.search(r"(通常時|AT間|ボーナス間|CZ間|有利区間)",
                            _norm(tb["title"]))
            out.append(_atom(kind, int(m.group(1)), KINDS[kind]["unit"],
                             role="EXPLICIT_CEILING",
                             phase=_cm.group(1) if _cm else None,
                             counted=_cm.group(1) if _cm else None,
                             benefit=split_benefit(benefit)[0],
                             certainty=split_benefit(benefit)[1],
                             raw=f"{tb['title'][:20]}: {val} / 恩恵={benefit}"))
    return out


def _count_note_of(note) -> str:
    """★値の後ろの括弧の但し書きは、空白を詰めて原文のまま残す★（review383 の1・2026-12-12 review386〜391）

    直す前（review383 より前）は括弧ごと捨てていたので、「600G（液晶G数）」と「600G（実G数）」が同じ天井の2票になった。
    ★機械は但し書きの意味（液晶か実か・数え方か目安か）を推し量らない★（2026-12-12）＝名簿の語で見分けたり、
    名簿に無い書き方を空にしたりすると、そのたびに別の書き方で反対の数え方の票へ寄せられ、2出典の一致になった
    （「実ゲーム数・前兆込み」「液晶上のゲーム数」「実回転数」「実消化ベース」…・Codex review386〜391 で6往復）。
    いまは但し書きが食い違う票は寄せずに割れたまま2AIへの問いにする（「目安」と「液晶G数」も割れて2AIへ）。
    2語の別名どうし（液晶G数と液晶ゲーム数）は票を比べる側（_counter_word）がそろえる。
    """
    return "".join(unicodedata.normalize("NFKC", str(note or "")).split())


def counting_note(note) -> bool:
    """★但し書きがあるか★（空白だけは無いのと同じ）＝割れた天井を2AIへ聞くかの目安（2026-12-12・review391）"""
    return bool(_count_note_of(note))


def from_condition_table(html: str) -> list:
    """「天井条件／天井恩恵」の表から採る（★DMMぱちタウンの形★）。

    2026-08-06。3出典が同じ天井を書いているのに、**書き方が違うだけで
    1票しか集まらない**状態だった。値と恩恵は**同じ表の中だけ**で結ぶ。
    """
    out = []
    for tb in _ht.tables(html):
        if tb.get("has_span"):
            continue                      # 列がずれる表は読まない
        raw = _norm(_ht.value_of(tb["pairs"], _COND_LABELS))
        # ★切り離してよいのは「短縮の但し書き」だけ★（2026-08-06）
        #   何でも切ると「※有利区間リセット時のみ」のような**意味を変える
        #   但し書き**まで捨ててしまう。短縮の話は条件つき天井として別に扱う。
        cut = _COND_NOTE.sub("", raw).strip()
        m = _COND_VALUE.match(cut)
        if not m:
            continue
        benefit = _norm(_ht.value_of(tb["pairs"], _BENEFIT_LABELS))
        benefit = re.sub(r"に当選$", "", benefit).strip()
        if not (benefit and _BENEFIT_OK.match(benefit)):
            continue                      # ★恩恵が取れなければ採らない★
        out.append(_atom("GAME", int(m.group("amount")), "G",
                         role="EXPLICIT_CEILING", phase=m.group("phase"),
                         counted=m.group("phase"),
                         count_note=_count_note_of(m.group("note")),
                         plus_alpha=bool(m.group("plus")),
                         benefit=split_benefit(benefit)[0],
                         certainty=split_benefit(benefit)[1],
                         raw=f"天井条件={raw[:60]} / 恩恵={benefit}"))
    return out


# 表ではなく、文章の流れの中に「ラベル 値」で並ぶ形（DMMぱちタウン）
#   例「天井突入条件 通常時1000G+α消化 ※設定変更時は650G+αに短縮 天井恩恵 ボーナスに当選」
_STOP = "".join(("。", chr(10)))
_TEXT_PAIR = re.compile(
    r"(?:天井突入条件|天井条件|天井到達条件)\s*"
    r"(?P<value>[^" + _STOP + r"]{3,70}?)\s*"
    r"(?:天井恩恵|恩恵)\s*"
    r"(?P<benefit>[^" + _STOP + r"]{2,30}?)"
    r"(?=\s*(?:リセット|ヤメ|打ち方|$|[" + _STOP + r"]))")


def from_text_pairs(text: str) -> list:
    """★表になっていない「天井突入条件 … 天井恩恵 …」も読む★（2026-08-06）

    DMMぱちタウンは表タグを使わずに並べているので、表として読む道具では
    拾えなかった。**同じ並びの中だけ**で値と恩恵を結ぶ（間に別の話が入る
    書き方は読まない）。
    """
    t = _norm(cut_user_area(text))
    out = []
    for m in _TEXT_PAIR.finditer(t):
        raw = m.group("value").strip()
        cut = _COND_NOTE.sub("", raw).strip()
        # 「1.…  2.…」のような箇条書きは、取り違えるので読まない
        if re.search(r"[0-9１-９]\s*[.．]", cut):
            continue
        mm = _COND_VALUE.match(cut)
        if not mm:
            continue
        ben = re.sub(r"に当選$|に突入$", "", m.group("benefit").strip())
        if not (ben and _BENEFIT_OK.match(ben)):
            continue
        out.append(_atom("GAME", int(mm.group("amount")), "G",
                         role="EXPLICIT_CEILING", phase=mm.group("phase"),
                         counted=mm.group("phase"),
                         count_note=_count_note_of(mm.group("note")),
                         plus_alpha=bool(mm.group("plus")),
                         benefit=split_benefit(ben)[0],
                         certainty=split_benefit(ben)[1],
                         raw=f"{raw[:50]} / 恩恵={ben}"))
    return out


def read_page(url: str, official_name: str, *,
              expected_maker: str = "", grant=None, page=None,
              dmm_identity: dict | None = None) -> dict:
    """1ページから天井の一式を採る。★機種が違えば何も採らない★"""
    out = {"url": url, "host": url.split("/")[2].lower().removeprefix("www."),
           "ok": False, "reason": "", "ceilings": [], "cz_names": set()}
    try:
        # ★用途を名乗ってから取りに行く★（2026-08-16・依頼218）
        # ★★取り直さない★★（2026-08-17・台帳#393／Codex依頼237の診断）
        #   ★穴の根本★＝ここで各読取器が自分で取り直していたので、
        #   「検証した本文」と「実際に読む本文」が同じであることを
        #   誰も保証していなかった（同じ型の穴が5回続いた原因）。
        #   渡されたら**その本文をそのまま読む**。
        #   渡されないときだけ自分で取る（投稿欄を落とすのも器の中でやる）。
        if page is None:
            page = _fp.fetch(url, "claim_material")
        html = page.cleaned_html
    except Exception as e:
        out["reason"] = f"取得できません: {e}"
        return out
    # ★材料の照合も厳格側で★（2026-08-02・Codex55回目。緩い側だと
    #   「機種名 新台 BLACK」のような未知の版名が装飾語の後ろで通り、
    #   別バージョンの値を2媒体一致で採用できた）
    # ★材料に使ってよいかは共通の関所で見る★（2026-08-17・台帳#390）
    #   ここに例外の扱いを写さない（4か所に写すと必ずずれる）
    # ★DMMの機種ページは DMM自身の決まりで確かめる★（2026-08-22・台帳#453）
    #   束の中身の検査は material_page_identity_ok に任せる
    #   （同じ規則を4か所に写さない）。
    ok, why = _mc.material_page_identity_ok(
        page, official_name, url=url,
        expected_maker=expected_maker, grant=grant,
        dmm_identity=dmm_identity)
    if not ok:
        out["reason"] = why
        return out
    text = _w._visible_text(html)
    lines = [x.strip() for x in text.splitlines()]
    seen, got = set(), []
    for c in (from_sentences(text) + from_table(html)
              + from_condition_table(html) + from_text_pairs(text)):
        # ★検証済みの恩恵名の対応表で書き方をそろえる★（Codex59回目）
        c["benefit"] = _benefit_alias(c["benefit"], official_name)
        # ★重複判定は事実の全部で★（Codex56〜57回目。
        #   (kind, amount)だけだと、同じG数の「通常時」と「AT間」の
        #   片方がページ内で消え、正しい2出典一致が成立しなかった。
        #   恩恵・確度を外すと、同じページ内の「1200G/AT」と「1200G/CZ」の
        #   後者＝反対情報が先着順で消え、比較の反対票規則が働かなかった）
        key = (c["kind"], c["amount"], c.get("counted"),
               c.get("benefit"), c.get("certainty"),
               # ★液晶／実の但し書きも事実の一部★（Codex review381 の1＝同じページの液晶600Gと実600Gの片方が消えた）
               _counter_word(c.get("count_note")))
        if key in seen:
            continue
        seen.add(key)
        got.append(c)
    out["ceilings"] = got
    # ★このページが「CZ＝〇〇」と書いている名前を控える★（突き合わせに使う）
    out["cz_names"] = cz_names_in_page(_w._visible_text(html))
    # ★天井の話がありそうなのに1つも採れないなら OK と言わない★（Codex指摘・再現済み）
    #   採れなかったことを「天井が無い」と読まれると、
    #   別の出典だけで採用してしまう。
    # ★SEO用の題の行は数えない★（2026-08-03・青ブタ実データ）
    #   P-WORLDの未導入ページは本文がまだ無く、題の「…天井 初打ち…」だけで
    #   「記述はあるが採れない（要確認）」の誤警報になっていた。
    _title_line = _w.page_title(html).strip()
    _body = [ln for ln in text.splitlines()
             if ln.strip() and ln.strip() != _title_line]
    _why = ceiling_gap_reason(_body)
    if _why and not got:
        out["ok"], out["reason"] = False, _why
        return out
    out["ok"] = True
    out["reason"] = "OK" if got else "天井の記述がありません"
    return out


NOT_PUBLISHED = "天井の欄はありますが、値がまだ載っていません"
NEEDS_LOOK = "天井の記述はあるが採れませんでした（要確認）"

# ★★「更新日だけの行」を外す★★（2026-09-13／Codexの指摘で狭めた）
#   ★はじめ「日付らしい数字」を場所を問わず消していた★＝
#   それだと `9999.99G` `1500.5枚` `2400-50枚` が日付に見えて丸ごと消え、
#   ★本物の値を「まだ載っていない」に倒す★（実際に4例とも再現した）。
#   ＝安全な向きは逆で、**行まるごとが更新日だと言い切れるときだけ**外す。
#   読めない書き方の更新日は NEEDS_LOOK のまま＝2AIの確認が1回増えるだけで、
#   ★値を見落とす方向には倒れない★。
#   ★同じ行に値が混ざっていたら外さない★（`最終更新日:2026/09/12 天井1200G`）。
_YMD = r"(\d{4})\s*[年/.\-]\s*(\d{1,2})\s*[月/.\-]\s*(\d{1,2})\s*日?"
_UPDATE_DATE_LINES = (
    re.compile(r"^\s*(?:最終)?更新日?\s*[:：]?\s*" + _YMD + r"\s*$"),
    re.compile(r"^\s*" + _YMD + r"\s*(?:に)?更新\s*$"),
)


def _is_update_date_line(line: str) -> bool:
    """★その行が「更新日」だけでできているか★（実在する日付であることも見る）"""
    for rx in _UPDATE_DATE_LINES:
        m = rx.match(str(line or ""))
        if not m:
            continue
        try:
            _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return False          # ★日付に見えて日付でない＝外さない★
        return True
    return False


def ceiling_gap_reason(body_lines) -> str:
    """★天井が1つも採れなかったとき、それが何なのかを分ける★
    （2026-09-12・台帳#649）

    ★何が起きていたか★＝DMMの機種ページの「天井突入条件」の中身が
    文字どおり「調査中」なのに、機械は「記述はあるが採れませんでした」と言い、
    手順書はその文言を見て2AIに原文を読ませていた。
    ＝★値が存在しない機種の原文を、毎晩2AIが読み直していた★
    （2026-09-12の実測＝候補4機種すべてで発生。読んだ結果も全部「調査中」）。

    ★分け方は語の名簿ではなく、数字の有無で見る★＝
    「調査中」「準備中」「未定」…を名簿にすると際限が無いうえ、
    出典が言い回しを変えるたびに壊れる。
    ★天井の欄に数字が1つも無いなら、そもそも採る値が無い★。

    ★次の行まで見る★＝表では見出しと値が別の行になるので、
    「天井」の行だけを見ると、値が在るのに「無い」と言ってしまう。

    返すもの: "" ＝天井の話が無い ／ NEEDS_LOOK ／ NOT_PUBLISHED
    """
    lines = [str(ln or "").strip() for ln in (body_lines or [])]
    hit = [i for i, ln in enumerate(lines)
           if any(w in ln for w in ("天井", "ゲーム数天井", "周期天井"))]
    if not hit:
        return ""
    near = []
    for i in hit:
        # ★★次の2行まで見る★★（2026-10-02）＝「天井突入条件 → 通常時 → 1200G」のように
        #   見出しと値のあいだに1行入る表で、値が在るのに「まだ載っていない」と読み、
        #   2AIが読まないまま天井が空欄になっていた。保存済みの実ページ7件では判定は変わらない。
        near += lines[i:i + 3]
    # ★★更新日の行は、天井の値として数えない★★（2026-09-13）
    #   ★何が起きていたか★＝DMMの機種ページは、節の見出し
    #   「天井・ゾーン・ヤメ時」のすぐ次の行が必ず「最終更新日:2026/09/12」で、
    #   ★その日付の数字だけで「値が在る」と読んでいた★。
    #   ＝天井の欄が「調査中」の機種まで NEEDS_LOOK になり、
    #   手順書はその文言を見て**毎晩2AIに原文を読ませていた**
    #   （実測＝2026-09-13の候補4機種すべて／このページの形は全機種共通）。
    #   直前の直し（台帳#649）は「天井突入条件→調査中」だけを見ていたので、
    #   ★同じページの別の見出しが日付を連れてくる形を素通りさせていた★。
    near = [ln for ln in near if not _is_update_date_line(ln)]
    return NEEDS_LOOK if any(ch.isdigit() for ln in near for ch in ln) \
        else NOT_PUBLISHED


def _atom(kind, amount, unit, **kw) -> dict:
    """天井1件の形（★条件まで含めて別物として扱う★・Codex138回目）。

    role       EXPLICIT_CEILING（出典が「通常時の天井」と書いた）
               / TABLE（表から）／ CONDITIONAL（設定変更後などの条件つき）
    phase      通常時 / AT中 …（どの場面の話か）
    after_event 設定変更 / 上位ST … （何のあとの話か・無ければ None）
    plus_alpha 「+α」が付くか（★999Gちょうどと999G+αは別物★）
    """
    got = {"kind": kind, "amount": amount, "unit": unit,
           "role": kw.get("role") or "TABLE", "phase": kw.get("phase"),
           "mode": kw.get("mode"), "after_event": kw.get("after_event"),
           "plus_alpha": bool(kw.get("plus_alpha")),
           "counted": kw.get("counted"),
           # 数え方の但し書き（液晶G数など）。★「通常時」と混ぜない★＝
           #   混ぜると、書いていない出典と書いた出典が別票になって届かない。
           #   ただし鍵には入れる（液晶G数と内部G数は別物）。
           "count_note": kw.get("count_note") or "",
           "benefit": kw.get("benefit") or "",
           "certainty": kw.get("certainty") or "", "raw": kw.get("raw") or ""}
    if kw.get("sentence"):
        got["sentence"] = kw["sentence"]      # ★条件つきの天井の原文の1文★（review408 の1・票の鍵には入れない）
    return got


def _key_raw(c: dict) -> str:
    """★項目名の指紋に使う鍵★＝但し書きを2語にそろえる前の形（前に案内した項目名を変えないため）

    ★但し書きの空白と全角・半角だけはそろえる★（review383 の4＝「液晶 G数」で作った名前を、書き方が直ったあと照合できなかった）。
    控えに但し書きつきの天井の記録はまだ無い（2026-12-09に数えた）ので、前の名前は変わらない。
    """
    if c.get("count_note"):
        c = {**c, "count_note": "".join(unicodedata.normalize("NFKC", str(c.get("count_note"))).split())}
    return _key_of(c)


def ceiling_field_aliases(sample: dict) -> list:
    """★同じ数え方の別の書き方（液晶G数・液晶ゲーム数…）で作った項目名★（先頭は今の名前）

    ★なぜ★（Codex review382 の3）＝出典が「液晶G数」を「液晶ゲーム数」に直すだけで項目名が変わり、記録済みを聞き直した。
    ★別の数え方（実）の名前は入れない★（液晶と実を取り違えない）。
    """
    import mode_grid as _mg
    out = [ceiling_field(sample)]
    cw = _counter_word(sample.get("count_note"))
    same = _mg.LCD_SAME if cw == "液晶ゲーム数" else _mg.REAL_SAME if cw == "実ゲーム数" else ()
    for al in sorted(same):
        v = ceiling_field({**sample, "count_note": al})
        if v not in out:
            out.append(v)
    # ★2語の別名でない但し書き（実消化ベースなど）は、前の版では空にしていた＝但し書きなしの名前も同じ候補の名前★
    #   （2026-12-12・Codex review393 の1＝前の版で読み違いと控えた・記録した名前が効かず、外した天井が戻った）
    if sample.get("count_note") and not cw in ("液晶ゲーム数", "実ゲーム数"):
        v = ceiling_field({k: x for k, x in sample.items() if k != "count_note"})
        if v not in out:
            out.append(v)
    return out


def noteless_alias(sample: dict) -> str:
    """★2語でない但し書きの候補の「但し書きなしの前の名前」★（無ければ空）

    ★控え（読み違い）の照合にだけ使い、記録（確定値）の照合には使わない★（2026-12-12・Codex review404 の2＝
    但し書きを読む前の版の「但し書きなし」の記録だけで、但し書き〈設定変更時のみ など〉のある候補が答え済みになり、
    条件の付いた天井を2AIが見直す機会が無かった）。問いの文が「前の記録に但し書きを足して記録し直すか外す」を案内する
    """
    cw = _counter_word(sample.get("count_note"))
    if sample.get("count_note") and cw not in ("液晶ゲーム数", "実ゲーム数"):
        return ceiling_field({k: x for k, x in sample.items() if k != "count_note"})
    return ""


def ceiling_field_variants(sample: dict) -> list:
    """★前の版が案内した項目名も含めた候補★（Codex review378 の1）＝
    設定変更後の天井の但し書きを読むようになる前は、但し書きなしの指紋で案内していた。
    ★同じ数え方の別名の名前（ceiling_field_aliases）も含む★。"""
    out = ceiling_field_aliases(sample)
    if sample.get("count_note"):
        v = ceiling_field({k: x for k, x in sample.items() if k != "count_note"})
        if v not in out:
            out.append(v)
    return out


def _key(c: dict) -> str:
    #   ★液晶／実の但し書きは別名を2語にそろえて比べる★（2026-12-09・Codex review377 の3）
    return _key_of({**c, "count_note": _counter_word(c.get("count_note")) or c.get("count_note")})


def _key_of(c: dict) -> str:
    """一致を見るための鍵。★恩恵と「何を数えるか」まで含める★

    ★2026-07-31・実際に再現した値漏れ★
      以前は `counted`（何を数えるか）を鍵に入れていなかったため、
      **「通常時1200G」と「AT間1200G」が同じ天井として採用された**。
      この2つはまったく別物で、AT間天井を通常時天井として出すと
      読者は打てない台を打つことになる。
    """
    #   ★2026-08-06・Codex138回目★
    #     役割・場面・モード・条件・+α まで鍵に入れる。
    #     「特殊モードの799G」と「通常時全体の最大799G」は**別の主張**であり、
    #     同じ数字でも賛成票にしてはいけない。
    return json.dumps({k: (c.get(k) if c.get(k) not in (None, False) else "")
                       #   ★+α は一致の判定に使わない★（2026-08-06・運営者決定）
                       #     「799G」と「799G+α」は同じ天井を指し、出典ごとの
                       #     書き方の違いにすぎない。表示は深い側（+α付き）に
                       #     そろえるので、読者が早く打ち始める事故にはならない。
                       for k in ("kind", "amount", "unit", "counted",
                                 "count_note", "benefit", "certainty", "role",
                                 "phase", "mode", "after_event")},
                      ensure_ascii=False, sort_keys=True)


def _base_key(c: dict) -> str:
    """「何を数えるか」だけを外した鍵（片方が書いていない場合の突き合わせ用）。"""
    #   ★「場面」も外す★（2026-08-06。phase は counted と同じことを指すので、
    #     ここに入れると「条件なしの票を条件つきへ寄せる」働きが死ぬ。
    #     実データで、すーぱぁびん娘の1200G天井が採れなくなって気づいた）
    return json.dumps({k: (c.get(k) if c.get(k) not in (None, False) else "")
                       for k in ("kind", "amount", "unit", "benefit",
                                 "certainty", "role", "mode", "after_event")},
                      ensure_ascii=False, sort_keys=True)


def _merge_unqualified(votes: dict) -> dict:
    """片方が「何を数えるか」を書いていないだけなら、書いてある方に寄せる。

    ★条件を書いてある方を必ず残す★
      「通常時1200G」と「1200G（条件の記載なし）」は食い違いではない。
      ただし**条件なしの側を採用すると条件が消える**ので、
      条件つきの方にまとめる（消える方向には倒さない）。
      条件つきが2種類ある（通常時とAT間）ときはまとめない＝食い違いとして残す。
    """
    groups: dict = {}
    for k, v in votes.items():
        groups.setdefault(_base_key(v["sample"]), []).append((k, v))
    out: dict = {}
    for _, items in groups.items():
        def _detail(x):               # 条件・但し書きのどちらかが書いてある
            return bool(x.get("counted") or x.get("count_note"))
        qualified = [(k, v) for k, v in items if _detail(v["sample"])]
        plain = [(k, v) for k, v in items if not _detail(v["sample"])]
        # ★スルー天井はまとめない★（2026-08-06・Codex123回目）
        #   スルーは「何をスルーしたか」が本体（CZ / REG / ボーナス）。
        #   条件なしの票を寄せると、**別の対象どうしが2票に見える**。
        if any(v["sample"].get("kind") == "THROUGH" for _, v in items):
            for k, v in items:
                out[k] = v
            continue
        if len(qualified) == 1 and plain:
            k, v = qualified[0]
            for _, pv in plain:
                v["sources"] |= pv["sources"]
                v["urls"] = set(v.get("urls") or ()) | set(pv.get("urls") or ())   # ★読んだ先も寄せる★（review375 の6）
                # ★寄せる時も+αを落とさない★（台帳#248）
                v["plus_alpha"] = v.get("plus_alpha") or pv.get("plus_alpha")
            out[k] = v
        elif len(qualified) == 2 and not plain:
            # ★片方だけが数え方の但し書きを書いている★（2026-08-06・実データ）
            #   「通常時1000G」と「通常時1000G（液晶G数）」は同じ主張。
            #   ★但し書きが両方にあって中身が違う場合は寄せない★
            #   （液晶G数と内部G数は数え方が違う＝別の天井）
            a, b = qualified[0][1]["sample"], qualified[1][1]["sample"]
            na, nb = a.get("count_note") or "", b.get("count_note") or ""
            same_rest = (a.get("counted") == b.get("counted")) and bool(na) != bool(nb)
            if same_rest:
                k, v = (qualified[0] if na else qualified[1])   # 詳しい方に寄せる
                other = (qualified[1] if na else qualified[0])[1]
                v["sources"] |= other["sources"]
                v["urls"] = set(v.get("urls") or ()) | set(other.get("urls") or ())   # ★読んだ先も寄せる★（review375 の6）
                v["plus_alpha"] = v.get("plus_alpha") or other.get("plus_alpha")    # ★寄せる時も+αを落とさない★（review384 の3）
                out[k] = v
            else:
                for k, v in items:
                    out[k] = v
        else:
            for k, v in items:
                out[k] = v
    return out


# ★「CZ」と名前が並んで書かれている形★（これ自体が「同じ物だ」という証拠）
#   ★括弧を必須にする／述語まで見る★（2026-08-06・Codex124回目）
#     以前は `CZ中は小役チャンスアップ` から「中は小役チャンス」を名前として拾い、
#     `非CZ「関所チャレンジ」` や `CZ「関所チャレンジ」ではない` も通していた。
_CZ_IS_NAMED = re.compile(
    r"CZ[「『（(](?P<a>[一-龥ぁ-んァ-ヶA-Za-z0-9]{2,12}"
    r"(?:チャレンジ|チャンス|バトル))[」』）)]"
    r"|(?P<b>[一-龥ぁ-んァ-ヶA-Za-z0-9]{2,12}(?:チャレンジ|チャンス|バトル))"
    r"\s*(?:は|が)\s*CZ(?:です|。|、|$)")
# ★この語が同じ文にあれば、CZ名として採らない★
_NOT_CZ = ("非CZ", "ではない", "ではありません", "候補", "示唆", "かもしれ", "とは限")


def cz_names_in_page(text: str) -> set:
    """そのページが「CZ＝〇〇」と書いている名前を集める。

    ★推測しない★（2026-08-06）
      「関所チャレンジ」がCZかどうかは、**ページ自身がそう書いている**
      ことだけを根拠にする。書いていないページの名前は数えない。
    """
    out = set()
    for sent in re.split(r"(?<=。)|\n", _norm(cut_user_area(text))):
        if any(w in sent for w in _NOT_CZ):
            continue                      # 打ち消し・推測の文からは採らない
        for m in _CZ_IS_NAMED.finditer(sent):
            got = m.group("a") or m.group("b")
            if got:
                out.add(_norm(got))
    return out


def verified_cz_names(pages: list, ctx: dict | None = None) -> list:
    """★独立2出典が同じ名前をCZだと書いている時だけ採る★

    ★ctx を渡すと DMM単独＋導入7日前以降の例外が効く★（2026-08-23）
    """
    from collections import Counter
    cnt = Counter()
    for p in pages:
        if not p.get("ok"):
            continue
        lin = _sl.vote_lineage(p["host"])
        if not lin:      # ★登録されていないサイトは票に数えない★
            continue
        for nm in (p.get("cz_names") or set()):
            cnt[(nm, lin)] += 1
    by_name: dict = {}
    for (nm, lin) in cnt:
        by_name.setdefault(nm, set()).add(lin)
    # ★票の数は source_lineage が決める★（2026-08-14・依頼192のP1）
    # ★採ってよいかは adoption_basis が決める★（2026-08-23）
    #   ★ここも通す★＝天井文の「CZ」を名前に寄せてよいかの判断なので、
    #   本体だけ直すと「天井は採れるがCZ名に寄せられない」半端な状態になる。
    _ctx = dict(ctx or {})
    return sorted(nm for nm, lins in by_name.items()
                  if _ab.classify_support(lins, _ctx)["accepted"])


def apply_cz_aliases(items: list, cz_names, page_names=None) -> list:
    """★確かめたCZ名を「CZ」に寄せる★（2026-08-06）

    ★寄せてよいのは「CZが1種類しか出てこない」時だけ★（Codex124回目）
      「〇〇はCZである」は**分類**の証拠でしかなく、天井文の「CZ」が
      その名前を指す証拠にはならない。CZが2種類ある機種では
        出典A: 関所チャレンジ6スルー ／ 出典B: 真剣チャレンジ6スルー
      が「CZの2票」に化ける。名前が1つに定まらない時は寄せない。
    """
    names = {_norm(str(n)) for n in (cz_names or []) if str(n).strip()}
    if len(names) != 1:
        return list(items)                # 1種類に定まらないなら寄せない
    if page_names is not None and len({_norm(str(x)) for x in page_names}) > 1:
        return list(items)                # そのページに複数のCZ名がある
    out = []
    for it in items:
        c = it.get("counted")
        if it.get("kind") == "THROUGH" and c and _norm(str(c)) in names:
            it = {**it, "counted": "CZ", "counted_as_written": c}
        out.append(it)
    return out


def ceiling_field(sample: dict) -> str:
    """★その天井を記録するときの項目名★（2026-09-27・台帳#717・Codexの指摘）

    ★なぜ要るか★＝案内を `--field ceiling` 固定にしていたので、
    天井が2つある機種で2つ目を記録すると★1つ目を上書きし、
    既にある `ceiling` の記録まで消える★（記録は項目名で入れ替わる）。
    ★候補ごとに別の名前にする★＝`ceiling#through-cz-6` のように
    種類・何を数えるか・値で決める（同じ候補なら毎回同じ名前になる）。
    ★使える字だけにする★＝英小文字・数字・ハイフン
    （日本語の「CZ間」などは記録の見出しに使わない）。
    ★★指紋は `_key` と同じ身元から作る★★（2026-09-27・Codexの指摘）＝
      ★直す前は kind・counted・amount の3つだけ★だったが、
      `compare()` が別候補と見るのは**11項目**（モード・場面・数え方の但し書き・
      役割・何のあと・単位・確からしさも見る）。
      ＝★モードだけ違う2つの天井が同じ項目名になり、また上書きが起きる★。
      ★同じ規則を2か所に書かない★＝身元の定義は `_key` の1か所。
    ★頭は読める形にする★（`ceiling#through-cz-6-…`）＝人が記録を探せるように。
    ★指紋は必ず付ける★＝頭は字を落とすので、
      「ボーナス」と「強チェリー」のように英数字が残らない名前でも分かれる。
    """
    kind = str(sample.get("kind") or "").lower() or "x"
    raw = str(sample.get("counted") or "")
    counted = re.sub(r"[^0-9a-z]+", "-", raw.lower()).strip("-")
    amount = re.sub(r"[^0-9]", "", str(sample.get("amount") or "")) or "x"
    head = "-".join(x for x in (kind, counted, amount) if x)
    sig = hashlib.sha1(_key_raw(sample).encode("utf-8")).hexdigest()[:6]
    return "ceiling#" + head + "-" + sig


#   ★★問いにも身元を残す★★（2026-09-27・Codexの指摘）＝
#     項目名だけ分けても、2AIが**どの天井の話か**を読み取れない
#     （「モードだけ違う2件」が同じ文面で2つ並ぶ）。
IDENT_LABELS = (("mode", "モード"), ("phase", "場面"),
                ("after_event", "何のあと"), ("count_note", "数え方の但し書き"),
                ("role", "出どころの役割"), ("certainty", "確からしさ"))


def _counter_word(note) -> str:
    """但し書きを液晶ゲーム数／実ゲーム数にそろえる（どちらでもなければ原文・無ければ空）"""
    import mode_grid as _mg
    s = "".join(unicodedata.normalize("NFKC", str(note or "")).split())
    if s in _mg.LCD_SAME:
        return "液晶ゲーム数"
    if s in _mg.REAL_SAME:
        return "実ゲーム数"
    return s


def ceiling_ident(sample: dict) -> dict:
    """★その天井を他と見分けるための添え書き★（空でないものだけ）"""
    out = {}
    for k, jp in IDENT_LABELS:
        v = sample.get(k)
        if v not in (None, "", False):
            out[jp] = str(v)
    return out


def ceiling_record_fields(sample: dict) -> dict:
    """★記録する値に必ず入れる項目★（機械が読めた分は値まで入れる）

    ★★なぜ要るか★★（2026-09-27・Codexの指摘・実測で再現した）＝
      案内が `kind・amount・unit・benefit・counted` だけだったので、
      ★モードだけ違う2件を案内どおり記録すると値が同一になり、
      材料へ取り込むときに2件目が捨てられた★
      （項目名を分けても、取り込みは**値**で同じ天井かを見る）。
      ＝上書きは止まったが、失う場所が「保存時」から「取り込み時」へ移っていた。
    ★顔ぶれは `confirmed_values` の1か所から取る★（書き写すと静かにずれる）。
    """
    import confirmed_values as _cv  # noqa: E402（重い取り込みなので使う時だけ）
    out = {}
    for k in _cv.ceiling_box_fields():
        v = sample.get(k)
        if v not in (None, "", False):
            if k == "count_note":
                # ★★但し書きは記録できる2語（液晶ゲーム数／実ゲーム数）に直して案内する★★（2026-12-09・Codex review373 の6）＝
                #   原文の「液晶G数」をそのまま案内すると、記録の口（check_shape）が断る。
                #   2語に寄せられない書き方（内部G数など）は案内しない（原文の書き方は ident に残る＝2AIが決める）
                v = _cv._detail_norm("count_note", v)
                import mode_grid as _mg
                if v not in _mg.COUNTERS:
                    continue
            out[k] = str(v)
    return out


def compare(pages: list, cz_names=None, ctx: dict | None = None) -> dict:
    """★値・種類・恩恵がすべて一致したものだけ採る★

    ★★採否は adoption_basis が決める★★（2026-08-23）
      ★ctx を渡さなければ今までとまったく同じ判定★＝独立2票のみ採用。
    """
    _ctx = dict(ctx or {})
    votes: dict = {}
    for p in pages:
        if not p.get("ok"):
            continue
        lin = _sl.vote_lineage(p["host"])
        if not lin:      # ★登録されていないサイトは票に数えない★
            continue
        # ★確かめたCZ名だけを「CZ」に寄せてから数える★（2026-08-06）
        for c in apply_cz_aliases(p["ceilings"], cz_names,
                                  page_names=p.get("cz_names")):
            k = _key(c)
            votes.setdefault(k, {"sample": c, "sources": set(), "fields": set(),
                                 # ★票の系列IDと、読んだページのURLは別に持つ★
                                 #   （2026-09-27・Codexの指摘）＝`sources` は
                                 #   `lin-chonborista` のような**系列ID**なので、
                                 #   2AIへ「読んだ先」として見せてもページに行けない。
                                 "urls": set(),
                                 "plus_alpha": False})
            votes[k]["sources"].add(lin)
            # ★出典ごとの原文の但し書きから作った項目名も覚える★（review379 の2＝出典の順番で名前が変わった）
            votes[k]["fields"].update(ceiling_field_aliases(c))   # ★但し書きなしの前の名前は入れない★（review382 の1）
            if p.get("url"):
                votes[k]["urls"].add(str(p["url"]))
            # ★+αは票を作る段でまとめる★（2026-08-07・台帳#248）
            #   同じ票にまとまるのに sample は**最初に来た1件だけ**なので、
            #   「999G」が先に来ると、あとから来た「999G+α」の+αが消えていた。
            #   ＝出典の並び順しだいで、読者が前兆ぶんを見込まずに打ち始める。
            if c.get("plus_alpha"):
                votes[k]["plus_alpha"] = True
    # ★恩恵が分からない天井は採らない★（2026-08-06。条件つき天井
    #   「設定変更後は650G+αに短縮」は恩恵が書かれていないことが多く、
    #   そのままだと**到達して何が起きるか分からない天井**を載せてしまう）
    # ★★スルー天井も同じ★★（2026-09-27・台帳#717）＝
    #   ★直す前はスルーだけこの決まりから外していた★（恩恵が別の文にあることが
    #   多いので、あとで埋まるだろうという前提）。埋まらないまま公開され、
    #   ★「天井：3スルー ／ 恩恵：」という、到達して何が起きるか分からない行が
    #   読者に出た★（彼女、お借りします・2026-09-26に40分後に取り消し）。
    # ★★黙って消さない★★（Codexの指摘3）＝落とした票は `missing_benefit` で返し、
    #   2AIへの問いにする。★読み取りは恩恵を採れない★（スルー天井の3つの形は
    #   どれも `benefit=""` で作る）ので、消すだけだと
    #   ★回数は読めているのに、その天井が永久に欠落する★。
    missing_benefit = []
    # ★恩恵の無い票も、片方だけ但し書きのある票どうしを先に寄せる★（エージェントの指摘＝「428G(液晶G数)」と「428G」が
    #   1出典ずつの問い2件に割れ、前に記録した名前でも片方が答え済みにならなかった）
    _nob = {k: v for k, v in votes.items() if not v["sample"].get("benefit")}
    if _nob:
        votes = {**{k: v for k, v in votes.items() if k not in _nob}, **_merge_unqualified(_nob)}
    for k, v in list(votes.items()):
        if v["sample"].get("benefit"):
            continue
        s = v["sample"]
        missing_benefit.append({
            "kind": s["kind"], "jp": KINDS[s["kind"]]["jp"],
            "amount": s["amount"], "unit": s.get("unit", ""),
            "counted": s.get("counted"), "sources": sorted(v["sources"]),
            # ★2AIが実際に開けるURL★（`sources` は票の系列IDで、ページに行けない）
            "urls": sorted(v.get("urls") or []),
            # ★★候補ごとに別の項目名にする★★（2026-09-27・Codexの指摘）＝
            #   案内が `--field ceiling` 固定だと、2つ目の答えが1つ目を上書きし、
            #   既にある `ceiling` の記録まで消える（記録は項目名で入れ替わる）。
            "field": ceiling_field(s),
            # ★前の版が案内した項目名★（答え済みの記録を見落として同じ天井を2本記録させない・review378 の1）
            "old_fields": sorted((set(v.get("fields") or ()) | set(ceiling_field_variants(s))) - {ceiling_field(s)}),
            # ★どの天井の話かを問いでも見分けられるように★（同じ指摘）
            "ident": ceiling_ident(s),
            # ★条件つきの天井は原文の1文も渡す★（review408 の1＝手前の限定〈モードA限定で〉を2AIが読めるように）
            "sentence": s.get("sentence") or "",
            # ★記録する値に必ず入れる項目★＝これを落とすと、項目名が別でも
            #   値が同じに見えて、2件目が材料へ取り込むときに捨てられる
            "record": ceiling_record_fields(s),
            # ★原文の但し書きもそのまま渡す★（2026-12-12・Codex review406 の1＝record には2語の但し書きしか入らず、
            #   「500G（モードAのみ）」にほかの条件の案内が出なかった）
            "count_note": s.get("count_note") or "",
            "why": "回数（値）は読めましたが、恩恵が読み取れていません"})
        del votes[k]
    # ★反対票を数えるための写し＝2語でない但し書きを外し、同じ _key と _merge_unqualified で束ね直す★（2026-12-12・Codex review409 の1・410 の1＝
    #   書き方の違う「800G（前兆込み）」「800G+α（前兆を含む）」「800G（目安）」が1票ずつに割れ、2票の600Gが採られて記事に入った。
    #   HEAD では但し書きを捨てていたので割れて保留になっていた＝HEAD と同じ数え方で反対票を数える）
    _alt: dict = {}
    for v in votes.values():
        s2 = dict(v["sample"])
        if counting_note(s2.get("count_note")) and _counter_word(s2.get("count_note")) not in ("液晶ゲーム数", "実ゲーム数"):
            s2["count_note"] = ""
        a2 = _alt.setdefault(_key(s2), {"sample": s2, "sources": set(), "fields": set(), "urls": set(), "plus_alpha": False})
        a2["sources"] |= set(v["sources"])
        a2["plus_alpha"] = a2["plus_alpha"] or bool(v.get("plus_alpha"))
    _alt = _merge_unqualified(_alt)
    _alt_by_kind: dict = {}
    for v in _alt.values():
        _alt_by_kind.setdefault((v["sample"]["kind"], v["sample"].get("counted")), []).append(v)
    votes = _merge_unqualified(votes)
    adopted, need_third = [], []
    # 同じ種類で値が割れていないかも見る（1200Gと1500Gが両方2票、はありえない）
    # ★束ねる単位は (kind, counted)★（2026-08-02・Codex56回目。
    #   kindだけだと「通常時」「AT間」の2つのG数天井が両方2出典一致でも
    #   互いに食い違い扱いになり、正しい情報を全部落としていた）
    by_kind: dict = {}
    for k, v in votes.items():
        by_kind.setdefault(
            (v["sample"]["kind"], v["sample"].get("counted")),
            []).append((k, v))
    # ★「条件なし」と「条件つき」が同じ種類に併存したら、その種類は全部保留★
    #   （2026-08-02・Codex56回目の反対票規則の一部。寄せ先が一意なら
    #     _merge_unqualified が済ませている＝ここに残る条件なしは
    #     どの天井の票か決められない。反対票かもしれない声を無視しない）
    _has_counted = {k for (k, c) in by_kind if c is not None}
    _has_plain = {k for (k, c) in by_kind if c is None}
    _ambiguous = _has_counted & _has_plain
    for (kind, _cnt), items in by_kind.items():
        # ★票の数は source_lineage が決める★（2026-08-14・依頼192のP1）
        # ★採ってよいかは adoption_basis が決める★（2026-08-23）
        _rival = len(items) > 1        # ★別の値を出している出典がある★
        _sups = [(k, v, _ab.classify_support(v["sources"],
                                             {**_ctx, "rival_values": _rival}))
                 for k, v in items]
        agreed = [(k, v) for k, v, sup in _sups if sup["accepted"]]
        # ★大手2サイトが合致したら採用する★（2026-08-06・運営者決定）
        #   これまでは「3つ目の出典が違う書き方をしていたら全部保留」だった。
        #   実際には、同じ天井を別の言い方で書いているだけのことが多く、
        #   **載っているのに載せられない**状態が続いていた（鮮度が命なのに）。
        #   ★本物の食い違い（2つ以上の候補がそれぞれ2出典を取った）は保留★
        # ★★但し書きが液晶・実の2語でない天井は機械が採らない★★（2026-12-12・Codex review401 の2＝「AT間600G（設定変更時のみ）」が
        #   2出典で一致すると、条件を外した600Gとして記事に入った。HEAD でも但し書きを捨てて同じことが起きていた）＝
        #   括弧が数え方か・目安か・適用の条件かは意味の判断なので、保留にして2AIが原文を読んで記録する（鉄則0z）
        _held_note = bool(agreed) and counting_note(agreed[0][1]["sample"].get("count_note")) and \
            _counter_word(agreed[0][1]["sample"].get("count_note")) not in ("液晶ゲーム数", "実ゲーム数")
        # ★束ね直した写しで、同じ種類に採れる票数の値が2つ以上あれば保留★（HEAD と同じ判定・review410 の1）
        _held_other = any(
            sum(1 for v in grp if _ab.classify_support(sorted(v["sources"]), {**_ctx, "rival_values": len(grp) > 1})["accepted"]) > 1
            for (k_a, _c_a), grp in _alt_by_kind.items() if k_a == kind)
        if len(agreed) == 1 and kind not in _ambiguous and not _held_note and not _held_other:
            c = dict(agreed[0][1]["sample"])
            c["sources"] = sorted(agreed[0][1]["sources"])
            # ★どんな根拠で採ったかを必ず残す★（2026-08-23・Codexの指摘P0）
            #   ★保存し忘れると検索の濃さに数えられてしまう★＝
            #   ここが抜けていたので、DMM単独の天井が普通のclaimとして
            #   数えられ、1出典だけの内容が検索に出る経路になっていた。
            c["basis"] = next(sup["basis"] for k3, v3, sup in _sups
                              if k3 == agreed[0][0])
            # ★表示は深い側（+α付き）にそろえる★（早く打ち始める事故を防ぐ）
            #   ★票そのものが持つ集約値を使う★（並び順に左右されない）
            c["plus_alpha"] = bool(agreed[0][1].get("plus_alpha"))
            # ★読んだ先と項目名の候補も残す★（読み違いと控えた天井を材料から外すため・review381 の4）
            c["_urls"] = sorted(agreed[0][1].get("urls") or ())
            # ★採った行の名前は、自分の今の名前・同じ数え方の別名・票の中の名前を全部持つ★（2026-12-12・Codex review394〜401 を整理）＝
            #   但し書きが2語でない天井は採らない（保留）ので、ほかの候補と名前が重なるのは同じ天井の書き方違いだけ。
            #   外しすぎても値が1つ記事から消えるだけ（安全側）、外さなすぎると2AIが読み違いとした値が載る（危ない側）ので、
            #   名前は削らず、取り違えは「いまの読んだ先が控えの読んだ先に収まるとき」の照合（drop_dismissed_adopted）で防ぐ
            c["_fields"] = sorted(set(agreed[0][1].get("fields") or ()) | set(ceiling_field_aliases(agreed[0][1]["sample"])))
            c["others"] = [{"amount": v["sample"]["amount"],
                            "benefit": v["sample"].get("benefit"),
                            "counted": v["sample"].get("counted"),
                            "sources": sorted(v["sources"])}
                           for k2, v in items if k2 != agreed[0][0]]
            adopted.append(c)
            # ★★採った天井と但し書きの違う候補は、票の数によらず2AIへ聞く★★（2026-12-09・Codex review375 の3）＝
            #   液晶600G が2出典・実800G が1出典だと実800G が others に残るだけで問いに出なかった。
            #   ★但し書きのある候補は書き方を問わず聞く★（2026-12-12・review391 の3＝「実消化ベース」の800Gが others に残った）
            #   ★採った側だけに但し書きがあるときも聞く★（review392 の4＝「600G（実消化ベース）」2出典と但し書きなしの800Gで問いが出なかった）
            _cn_a = _counter_word(agreed[0][1]["sample"].get("count_note"))
            _diff = [(k2, v) for k2, v in items if k2 != agreed[0][0]
                     and (counting_note(v["sample"].get("count_note")) or bool(_cn_a))
                     and _counter_word(v["sample"].get("count_note")) != _cn_a]
            if _diff:
                need_third.append({
                    "kind": kind, "jp": KINDS[kind]["jp"],
                    "why": "但し書き（液晶ゲーム数・実ゲーム数など）の違う別の天井があります（原文の但し書きを見て決めてください）",
                    "candidates": [{"amount": v["sample"]["amount"],
                                    "counted": v["sample"].get("counted"),
                                    # ★確度・モード・条件も渡す★（review400 の2＝「AT濃厚」と「AT確定」の2候補が問いの文で見分けられなかった）
                                    "certainty": v["sample"].get("certainty"),
                                    "mode": v["sample"].get("mode"),
                                    "after_event": v["sample"].get("after_event"),
                                    "count_note": v["sample"].get("count_note"),
                                    "urls": sorted(v.get("urls") or ()),
                                    "field": ceiling_field(v["sample"]),
                                    "old_fields": sorted(set(v.get("fields") or ()) - {ceiling_field(v["sample"])}),
                                    "noteless_field": noteless_alias(v["sample"]),   # ★控えの照合だけに使う前の名前★（review404 の2）
                                    "benefit": v["sample"]["benefit"],
                                    "sources": sorted(v["sources"])}
                                   for _, v in [agreed[0][:2]] + _diff]})
        else:
            need_third.append({
                "kind": kind, "jp": KINDS[kind]["jp"],
                "why": ((f"原文に但し書き（{agreed[0][1]['sample'].get('count_note')}）があります"
                         if _held_note and len(agreed) == 1 else
                         "出典が食い違っています" if len(agreed) != 1 and len(items) > 1
                         else "1つの出典にしかありません")
                        # ★但し書きのある候補があれば、どの分かれ方でも同じ案内を添える★（review403 の1＝2出典どうしで割れると案内が出なかった）
                        + (CONDITION_NOTE_HINT if any(counting_note(v["sample"].get("count_note"))
                                                      and _counter_word(v["sample"].get("count_note"))
                                                      not in ("液晶ゲーム数", "実ゲーム数") for _, v in items) else "")),
                "candidates": [{"amount": v["sample"]["amount"],
                                "counted": v["sample"].get("counted"),
                                # ★確度・モード・条件も渡す★（review400 の2＝「AT濃厚」と「AT確定」の2候補が問いの文で見分けられなかった）
                                "certainty": v["sample"].get("certainty"),
                                "mode": v["sample"].get("mode"),
                                "after_event": v["sample"].get("after_event"),
                                # ★原文の但し書きと読んだURLも渡す★（2026-12-09・Codex review373 の3＝液晶と実の2つの天井を見分けて答えられるように）
                                "count_note": v["sample"].get("count_note"),
                                "urls": sorted(v.get("urls") or ()),
                                "field": ceiling_field(v["sample"]),     # ★候補ごとの項目名★（review378 の2）
                                "old_fields": sorted(set(v.get("fields") or ()) - {ceiling_field(v["sample"])}),
                                "noteless_field": noteless_alias(v["sample"]),   # ★控えの照合だけに使う前の名前★（review404 の2）
                                "benefit": v["sample"]["benefit"],
                                "sources": sorted(v["sources"])} for _, v in items]})
    return {"adopted": adopted, "need_third": need_third,
            # ★値は読めたが恩恵が分からない天井★（2026-09-27・台帳#717）
            #   ★採らないが、2AIへは必ず届ける★（`add_machine_run` が問いにする）
            "missing_benefit": missing_benefit}


# ---------------------------------------------------------------- selftest

def selftest() -> int:
    results = []
    nl = chr(10)

    def t(name, cond):
        results.append((name, bool(cond)))
        print(("✅" if cond else "❌") + " " + name)

    _cd = conditional_ceilings("設定変更後は600G(液晶G数)に短縮。設定変更後は600G(実G数)に短縮。")
    t("★★設定変更後の天井も、数の後ろの括弧の但し書きを残す★★（Codex review375 の2）",
      sorted(c.get("count_note") for c in _cd) == ["実G数", "液晶G数"])
    t("★液晶／実の但し書きをそろえる★",
      _counter_word("液晶Ｇ数") == "液晶ゲーム数" and _counter_word("実G数") == "実ゲーム数"
      and _counter_word("") == "" and _counter_word("内部G数") == "内部G数")
    # ★★記録の案内の但し書きは2語に直す・寄せられない書き方は案内しない★★（2026-12-09・Codex review373 の6）
    t("★恩恵の問いの記録の案内：「液晶G数」は「液晶ゲーム数」で案内する★",
      ceiling_record_fields({"kind": "GAME", "amount": 600, "unit": "G", "count_note": "液晶G数"}).get("count_note")
      == "液晶ゲーム数")
    t("★恩恵の問いの記録の案内：「内部G数」は案内しない（2AIが決める）★",
      "count_note" not in ceiling_record_fields({"kind": "GAME", "amount": 600, "unit": "G", "count_note": "内部G数"}))

    S = ("天井は周期天井とゲーム数天井の2種類が存在する。"
         "各キャラの娘ポイントが最大10周期に到達すると周期天井となり、CZに当選する。"
         "通常時を最大1200G消化するとゲーム数天井に到達し、ATに当選する。")
    got = from_sentences(S)
    g = next((x for x in got if x["kind"] == "GAME"), None)
    c = next((x for x in got if x["kind"] == "CYCLE"), None)
    t("★★文章から 値・数える対象・恩恵 を一式で採る★★",
      g and g["amount"] == 1200 and g["counted"] == "通常時" and g["benefit"] == "AT")
    t("　周期天井も採れる", c and c["amount"] == 10 and c["benefit"] == "CZ")
    t("★恩恵が文になっていたら採らない（短い語だけ）★",
      from_sentences("通常時を最大1200G消化するとゲーム数天井に到達し、"
                     "状況によっては上位ATに直行する場合もあるとされているものに当選") == [])

    LH = ("<h3>AT天井</h3><table>"
          "<tr><th>天井G数</th><td>1200G</td></tr>"
          "<tr><th>恩恵</th><td>AT当選</td></tr></table>")
    tb = from_table(LH)
    t("★★表からも同じ形で採れる★★（実在形＝1つの表に値と恩恵）",
      tb and tb[0]["amount"] == 1200 and tb[0]["benefit"] == "AT")
    t("★★表題の「AT間」を捨てない★★"
      "（条件なし票として通常時へ寄せられた・Codex61回目）",
      from_table("<h3>AT間天井</h3><table>"
                 "<tr><th>天井G数</th><td>1200G</td></tr>"
                 "<tr><th>恩恵</th><td>AT当選</td></tr></table>"
                 )[0]["counted"] == "AT間"
      and from_table(LH)[0]["counted"] is None)
    t("★★非表示の天井表を採らない★★（Codex63回目）",
      from_table("<h3>AT天井</h3><table>"
                 "<tr><th>天井G数</th><td>1200G</td></tr>"
                 "<tr><th>恩恵</th><td>AT当選</td></tr></table>"
                 "<div hidden><h3>旧天井</h3><table>"
                 "<tr><th>天井G数</th><td>1500G</td></tr>"
                 "<tr><th>恩恵</th><td>AT当選</td></tr></table></div>"
                 )[0]["amount"] == 1200
      and len(from_table("<div hidden><table>"
                         "<tr><th>天井G数</th><td>1500G</td></tr>"
                         "<tr><th>恩恵</th><td>AT当選</td></tr></table></div>")) == 0)
    t("★★別区画の恩恵を天井に結合しない★★（Codex59回目・合成HTML）",
      from_table("<h3>AT天井</h3><table>"
                 "<tr><th>天井G数</th><td>1200G</td></tr></table>"
                 "<h3>フリーズ</h3><table>"
                 "<tr><th>恩恵</th><td>上位AT</td></tr></table>") == [])
    t("★★『AT』と『AT当選』を同じ恩恵として扱う★★（実データの差）",
      normalize_benefit("AT当選") == normalize_benefit("AT") == "AT"
      and normalize_benefit("CZ当選濃厚") == "CZ")
    t("　意味の違う語まで揃えない（『AT』と『上位AT』は別）",
      normalize_benefit("上位AT当選") != normalize_benefit("AT当選"))
    t("　見出しの飾りを落として数える対象にする",
      normalize_counted("▼ゲーム数天井 通常時") == "通常時")
    t("★★恩恵が無ければ採らない（値だけ載せない）★★",
      from_table("<table><tr><th>天井G数</th><td>1200G</td></tr>"
                 "<tr><th>解説</th><td>通常時の抽選</td></tr></table>") == [])
    t("　単位が合わなければ採らない",
      from_table("<table><tr><th>天井G数</th><td>1200pt</td></tr>"
                 "<tr><th>恩恵</th><td>AT当選</td></tr></table>") == [])

    A = {"url": "https://nana-press.com/x", "host": "nana-press.com", "ok": True,
         "ceilings": [{"kind": "GAME", "amount": 1200, "unit": "G",
                       "counted": "通常時", "benefit": "AT", "raw": ""}]}
    B = {"url": "https://chonborista.com/y", "host": "chonborista.com", "ok": True,
         "ceilings": [{"kind": "GAME", "amount": 1200, "unit": "G",
                       "counted": None, "benefit": "AT", "raw": ""}]}
    r = compare([A, B])
    t("★2出典で値も恩恵も一致すれば採用★",
      len(r["adopted"]) == 1 and r["adopted"][0]["amount"] == 1200)
    C = {**B, "ceilings": [{**B["ceilings"][0], "benefit": "CZ"}]}
    r2 = compare([A, C])
    t("★★値が同じでも恩恵が違えば採らない★★（値だけ合っても採用しない）",
      not r2["adopted"] and r2["need_third"])
    D = {**B, "ceilings": [{**B["ceilings"][0], "amount": 1500}]}
    r3 = compare([A, D])
    t("　値が違えば採らない", not r3["adopted"])
    t("　1出典だけなら採らない", not compare([A])["adopted"])
    # ★★液晶2出典・実1出典でも、実の天井を2AIへ聞く★★（Codex review375 の3）
    _L = {"kind": "GAME", "amount": 600, "unit": "G", "counted": "AT間", "count_note": "液晶G数", "benefit": "AT", "raw": ""}
    _R = {**_L, "amount": 800, "count_note": "実G数"}
    _pa = {"url": "https://nana-press.com/c", "host": "nana-press.com", "ok": True, "ceilings": [_L, _R]}
    _pb = {"url": "https://slopachi-quest.com/c", "host": "slopachi-quest.com", "ok": True, "ceilings": [_L]}
    _rc = compare([_pa, _pb])
    t("★★液晶600G（2出典）を採っても、実800G（1出典）を液晶／実の問いに残す★★",
      any(x.get("amount") == 600 for x in _rc["adopted"])
      and any(any(c.get("amount") == 800 and c.get("count_note") == "実G数" for c in nt.get("candidates") or [])
              for nt in _rc["need_third"]))
    _rn = compare([{"url": "https://nana-press.com/n", "host": "nana-press.com", "ok": True, "ceilings": [_L]},
                   {"url": "https://slopachi-quest.com/n", "host": "slopachi-quest.com", "ok": True,
                    "ceilings": [{**_L, "count_note": "液晶ゲーム数"}]}])
    _nt8 = [c9 for nt in _rc["need_third"] for c9 in nt.get("candidates") or [] if c9.get("amount") == 800]
    t("★★割れた天井の候補に、同じ数え方の別名（実ゲーム数）で作った前の名前も渡す★★（review380 の3）",
      len(_nt8) == 1 and ceiling_field({**_R, "count_note": "実ゲーム数"}) in (_nt8[0].get("old_fields") or []))
    t("★★「液晶G数」と「液晶ゲーム数」は同じ天井の2票に数える★★（review377 の3）",
      len(_rn["adopted"]) == 1 and _rn["adopted"][0]["amount"] == 600 and not _rn["need_third"])
    t("★★割れた天井の候補ごとに別の項目名を付ける（区間が違えば違う名前）★★（review378 の2）",
      len({ceiling_field({**_L, "counted": c9, "count_note": n9})
           for c9 in ("通常時", "AT間") for n9 in ("液晶G数", "実G数")}) == 4)
    t("★★前の版の項目名（但し書きなしの指紋）も候補に入る★★（review378 の1）",
      ceiling_field_variants({**_L, "count_note": "液晶G数"})[-1]
      == ceiling_field({k9: x9 for k9, x9 in _L.items() if k9 != "count_note"}))
    t("★★同じ数え方の別名で作った名前を候補に入れ、別の数え方（実）の名前は入れない★★（review382 の3）",
      ceiling_field({**_L, "count_note": "液晶ゲーム数"}) in ceiling_field_aliases({**_L, "count_note": "液晶G数"})
      and ceiling_field({**_L, "count_note": "実G数"}) not in ceiling_field_aliases({**_L, "count_note": "液晶G数"})
      and ceiling_field({k9: x9 for k9, x9 in _L.items() if k9 != "count_note"})
      not in ceiling_field_aliases({**_L, "count_note": "液晶G数"}))
    # ★★設定変更後の天井は「に短縮」に掛かる値を採る（「から」の前の短縮前の値を採らない）★★（2026-12-12・Codex review386 の1）
    t("★★「600G（液晶G数）から500Gに短縮」は500Gを採る★★",
      [c9.get("amount") for c9 in conditional_ceilings("設定変更後は600G（液晶G数）から500Gに短縮。")] == [500])
    t("★★但し書きが無くても「600Gから500Gに短縮」は500Gを採る★★",
      [c9.get("amount") for c9 in conditional_ceilings("設定変更後は天井が600Gから500Gに短縮。")] == [500])
    t("　（対照）「500G（液晶G数）に短縮」は今までどおり500Gと但し書きを採る",
      [(c9.get("amount"), c9.get("count_note")) for c9 in conditional_ceilings("設定変更後は500G(液晶G数)に短縮。")]
      == [(500, "液晶G数")])
    # ★★名簿の書き方を中に含む但し書きは、含む方の2語として読む（注記なしの票に寄せない）★★（2026-12-12・Codex review386 の2）
    _tb_l = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（液晶G数）</td></tr>"
                                 "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _tb_r = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（実ゲーム数・前兆込み）</td></tr>"
                                 "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    t("★★「600G（実ゲーム数・前兆込み）」の但し書きは原文のまま残る（2語に推し量らない）★★（review388 の1）",
      [c9.get("count_note") for c9 in _tb_r] == ["実ゲーム数・前兆込み"])
    _rq = compare([{"url": "https://nana-press.com/q", "host": "nana-press.com", "ok": True, "ceilings": _tb_l},
                   {"url": "https://slopachi-quest.com/q", "host": "slopachi-quest.com", "ok": True, "ceilings": _tb_r}])
    t("★★液晶G数の1票と「実ゲーム数・前兆込み」の1票を、液晶の天井の2出典に数えない★★",
      not _rq["adopted"] and bool(_rq["need_third"]))
    t("　（対照）但し書きは書き方を問わず原文のまま残す（空白だけ詰める）",
      _count_note_of("液晶G数・実G数") == "液晶G数・実G数" and _count_note_of("実G数換算で約450G") == "実G数換算で約450G"
      and _count_note_of("目安") == "目安" and _count_note_of(" 液晶　上の ゲーム数") == "液晶上のゲーム数"
      and _count_note_of("") == "")
    _tb_u = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（液晶上のゲーム数）</td></tr>"
                                 "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _rq2 = compare([{"url": "https://nana-press.com/q2", "host": "nana-press.com", "ok": True, "ceilings": _tb_u},
                    {"url": "https://slopachi-quest.com/q2", "host": "slopachi-quest.com", "ok": True, "ceilings": _tb_r}])
    t("★★「液晶上のゲーム数」の1票を、実ゲーム数の天井の賛成票に数えない★★（review387 の2）",
      [c9.get("count_note") for c9 in _tb_u] == ["液晶上のゲーム数"] and not _rq2["adopted"] and bool(_rq2["need_third"]))
    _tb_i = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（液晶とは別の内部G数）</td></tr>"
                                 "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _rq4 = compare([{"url": "https://nana-press.com/q4", "host": "nana-press.com", "ok": True, "ceilings": _tb_l},
                    {"url": "https://slopachi-quest.com/q4", "host": "slopachi-quest.com", "ok": True, "ceilings": _tb_i}])
    t("★★「液晶とは別の内部G数」の1票を、液晶G数の天井の賛成票に数えない★★（review388 の1）",
      not _rq4["adopted"] and bool(_rq4["need_third"]))
    _tb_c = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（実G数換算で約450G）</td></tr>"
                                 "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _tb_x = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（実G数）</td></tr>"
                                 "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _rq3 = compare([{"url": "https://nana-press.com/q3", "host": "nana-press.com", "ok": True, "ceilings": _tb_c},
                    {"url": "https://slopachi-quest.com/q3", "host": "slopachi-quest.com", "ok": True, "ceilings": _tb_x}])
    t("★★「実G数換算で約450G」の票を、実ゲーム数600Gの賛成票に数えない★★（review387 の3）",
      not any(c9.get("amount") == 600 for c9 in _rq3["adopted"]))
    t("★★換算の但し書きの候補は、原文の但し書きとURLを持ったまま割れた天井に残る（2AIへ回る）★★（review388）",
      any(c9.get("count_note") == "実G数換算で約450G" and "https://nana-press.com/q3" in (c9.get("urls") or [])
          for nt9 in _rq3["need_third"] for c9 in (nt9.get("candidates") or [])))
    t("★★「600Gから大幅に短縮」は短縮前の600Gを採らない（短縮後の数が無い）★★（review387 の1）",
      conditional_ceilings("設定変更後は天井が600Gから大幅に短縮。") == [])
    t("★★「設定変更後は600Gで、上位ST後は400Gに短縮」の400Gを設定変更後の天井にしない★★（review387 の1）",
      [(c9.get("amount"), c9.get("after_event")) for c9 in conditional_ceilings("設定変更後は600Gで、上位ST後は400Gに短縮。")]
      == [(400, "上位ST")])
    t("★★「500G＋前兆32Gに短縮」は数を選ばない（前兆の32Gを天井にしない）★★（review387・388 の2）",
      conditional_ceilings("設定変更後は500G＋前兆32Gに短縮。") == []
      and conditional_ceilings("設定変更後は500G＋前兆（前兆は32G）に短縮。") == [])
    t("★★「100G浅くなり、500Gに短縮」のように数が2つあれば数を選ばない（後ろの数を推し量らない）★★（review388 の2）",
      conditional_ceilings("設定変更後は天井が100G浅くなり、500Gに短縮。") == [])
    t("★★前兆の話・範囲・は抜きの条件の並びから数を選ばない★★（review390 の1・2・3）",
      conditional_ceilings("設定変更後は天井ゲーム数は従来どおりで、ボーナス当選後の前兆は32Gに短縮。") == []
      and conditional_ceilings("設定変更後は500～600Gに短縮。") == []
      and [(c9.get("amount"), c9.get("after_event")) for c9 in conditional_ceilings("設定変更後600G、上位ST後は400Gに短縮。")]
      == [(400, "上位ST")])
    _nt_r = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（実消化ベース）</td></tr>"
                                 "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _nt_x = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（実際は前後します）</td></tr>"
                                 "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    t("★★「実消化ベース」「実際は前後します」も原文のまま残す★★（review390 の5・6・391）",
      [c9.get("count_note") for c9 in _nt_r] == ["実消化ベース"] and [c9.get("count_note") for c9 in _nt_x] == ["実際は前後します"])
    _nt_k = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（実回転数）</td></tr>"
                                 "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _rq5 = compare([{"url": "https://nana-press.com/q5", "host": "nana-press.com", "ok": True, "ceilings": _tb_l},
                    {"url": "https://slopachi-quest.com/q5", "host": "slopachi-quest.com", "ok": True, "ceilings": _nt_k}])
    t("★★「実回転数」の1票を、液晶G数の天井の賛成票に数えない（書き方を問わず但し書きが違えば割れる）★★（review391 の1）",
      not _rq5["adopted"] and bool(_rq5["need_third"]))
    _rq6 = compare([{"url": "https://nana-press.com/q6", "host": "nana-press.com", "ok": True, "ceilings": _tb_l},
                    {"url": "https://slopachi-quest.com/q6", "host": "slopachi-quest.com", "ok": True, "ceilings": _tb_l},
                    {"url": "https://chonborista.com/q6", "host": "chonborista.com", "ok": True,
                     "ceilings": [{**_nt_r[0], "amount": 800}]}])
    t("★★液晶600Gを2出典で採っても、「実消化ベース」の800Gを2AIへの問いに残す★★（review391 の3）",
      any(c9.get("amount") == 600 for c9 in _rq6["adopted"])
      and any(c9.get("amount") == 800 and c9.get("count_note") == "実消化ベース"
              for nt9 in _rq6["need_third"] for c9 in (nt9.get("candidates") or [])))
    t("★★「500G（前兆込み）に短縮」は500Gを採り、但し書きを残す★★（review392 の2）",
      [(c9.get("amount"), c9.get("count_note")) for c9 in conditional_ceilings("設定変更後は500G（前兆込み）に短縮。")]
      == [(500, "前兆込み")])
    t("★★「待ち時間は32Gに短縮」のように別の主語の数を天井にしない★★（review392 の3）",
      conditional_ceilings("設定変更後は天井ゲーム数は従来どおりで、ボーナス当選までの待ち時間は32Gに短縮。") == [])
    _tb_up = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（液晶上のゲーム数）</td></tr>"
                                  "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _ra7 = compare([{"url": "https://nana-press.com/a7", "host": "nana-press.com", "ok": True, "ceilings": _tb_up},
                    {"url": "https://slopachi-quest.com/a7", "host": "slopachi-quest.com", "ok": True, "ceilings": _tb_up}])
    t("★★但し書きが2語でない天井は、2出典が一致しても機械が採らず、保留にして2AIへ渡す（2語の但し書きは採る）★★（review401 の2）",
      _ra7["adopted"] == []
      and any("但し書き（液晶上のゲーム数）" in str(nt9.get("why")) for nt9 in _ra7["need_third"])
      and len(compare([{"url": "https://nana-press.com/a8", "host": "nana-press.com", "ok": True, "ceilings": _tb_l},
                       {"url": "https://slopachi-quest.com/a8", "host": "slopachi-quest.com", "ok": True,
                        "ceilings": _tb_l}])["adopted"]) == 1)
    _tb_8 = from_condition_table("<table><tr><th>天井条件</th><td>AT間800G</td></tr>"
                                 "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _ra9 = compare([{"url": "https://nana-press.com/a9", "host": "nana-press.com", "ok": True, "ceilings": _tb_l},
                    {"url": "https://slopachi-quest.com/a9", "host": "slopachi-quest.com", "ok": True, "ceilings": _tb_l},
                    {"url": "https://chonborista.com/a9", "host": "chonborista.com", "ok": True, "ceilings": _tb_8}])
    t("★★採った側だけに但し書き（液晶G数）があっても、但し書きなしの800Gを2AIへの問いに残す★★（review392 の4）",
      any(c9.get("amount") == 600 for c9 in _ra9["adopted"])
      and any(c9.get("amount") == 800 for nt9 in _ra9["need_third"] for c9 in (nt9.get("candidates") or [])))
    t("★★「500G（前兆は10～32G）に短縮」は500Gを採る（括弧の中の範囲は見ない）・「前兆が32Gに短縮」は数を選ばない★★（review393 の2・3）",
      [c9.get("amount") for c9 in conditional_ceilings("設定変更後は500G（前兆は10～32G）に短縮。")] == [500]
      and conditional_ceilings("設定変更後は前兆が32Gに短縮。") == [])
    _sm9 = {"kind": "GAME", "amount": 600, "unit": "G", "counted": "AT間", "benefit": "AT", "count_note": "実消化ベース"}
    t("★★2語の別名でない但し書きの候補は、前の版の名前（但し書きなし）も同じ候補の名前に含める★★（review393 の1）",
      ceiling_field({k9: x9 for k9, x9 in _sm9.items() if k9 != "count_note"}) in ceiling_field_aliases(_sm9)
      and ceiling_field({k9: x9 for k9, x9 in _sm9.items() if k9 != "count_note"})
      not in ceiling_field_aliases({**_sm9, "count_note": "実G数"}))
    _nf7 = ceiling_field({k9: x9 for k9, x9 in _tb_up[0].items() if k9 != "count_note"})
    t("★★保留にした天井の候補に、前の版の名前（但し書きなし）が入る（前の記録・控えで答え済みにできる）★★（review394 の3）",
      any(_nf7 in (c9.get("old_fields") or []) for nt9 in _ra7["need_third"] for c9 in (nt9.get("candidates") or [])))
    _cnd_tb = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（設定変更時のみ）</td></tr>"
                                   "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _cnd = compare([{"url": "https://nana-press.com/cd", "host": "nana-press.com", "ok": True,
                     "ceilings": from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（設定変更時のみ）</td></tr>"
                                                      "<tr><th>天井恩恵</th><td>AT</td></tr></table>")},
                    {"url": "https://slopachi-quest.com/cd", "host": "slopachi-quest.com", "ok": True,
                     "ceilings": from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（設定変更時のみ）</td></tr>"
                                                      "<tr><th>天井恩恵</th><td>AT</td></tr></table>")}])
    t("★★「AT間600G（設定変更時のみ）」が2出典で一致しても、条件を外した600Gとして採らない★★（review401 の2）",
      _cnd["adopted"] == [] and any("設定変更時のみ" in str(nt9.get("why")) and "reset#" in str(nt9.get("why"))
                                    for nt9 in _cnd["need_third"]))
    _cnd2 = compare([{"url": "https://nana-press.com/ce", "host": "nana-press.com", "ok": True,
                      "ceilings": _cnd_tb + _tb_8},
                     {"url": "https://slopachi-quest.com/ce", "host": "slopachi-quest.com", "ok": True,
                      "ceilings": _cnd_tb + _tb_8}])
    t("★★但し書きのある候補が2出典どうしで割れても、適用の条件なら reset#… で記録して ceiling の候補を控える案内が出る★★（review403 の1・2）",
      any("reset#" in str(nt9.get("why")) and "ceiling_dismiss" in str(nt9.get("why")) for nt9 in _cnd2["need_third"]))
    t("★★手前の同じ区切りに条件語があれば（「設定変更後を除く上位ST後は」）・読点のあとが「かつ」なら（「AT終了後、かつ上位ST後は」）数を選ばない★★（review398 の1・399 の1）",
      conditional_ceilings("設定変更後を除く上位ST後は500Gに短縮。") == []
      and conditional_ceilings("AT終了後、かつ上位ST後は500Gに短縮。") == []
      and [c9.get("after_event") for c9 in conditional_ceilings("AT終了後、上位ST後は500Gに短縮。")] == ["上位ST"])
    t("★★「上位STは40Gから20Gに短縮」の上位STそのものの長さを天井にしない（条件語のあとの「後・時」は必須）★★（review402 の3）",
      conditional_ceilings("上位STの継続ゲーム数について。上位STは40Gから20Gに短縮。") == []
      and [c9.get("after_event") for c9 in conditional_ceilings("設定変更時は500Gに短縮。")] == ["設定変更"])
    t("★★「短縮されることはありません」「短縮されません」の数は選ばない★★（review405 の3）",
      conditional_ceilings("設定変更後は通常時の天井ゲーム数が1,200Gから、1,000Gに短縮されることはありません。") == []
      and conditional_ceilings("設定変更後は500Gに短縮されません。") == []
      and [c9.get("amount") for c9 in conditional_ceilings("設定変更後は500Gに短縮されます。")] == [500])
    t("★★「に短縮」のあとが肯定の形でなければ数を選ばない（「短縮されない」「短縮せず」）★★（review406 の2）",
      conditional_ceilings("設定変更後は天井が600Gから、500Gに短縮されない。") == []
      and conditional_ceilings("設定変更後は500Gに短縮せず、600Gのまま。") == []
      and conditional_ceilings("設定変更後は500Gに短縮、恩恵はAT。") == []
      and conditional_ceilings("設定変更後は500G（液晶G数）に短縮、ただしモードAのみ。") == []
      and conditional_ceilings("設定変更後は天井が600Gから、500Gに短縮 されない。") == []
      and [c9.get("amount") for c9 in conditional_ceilings("（設定変更後は500Gに短縮されます）。")] == [500]
      and [c9.get("amount") for c9 in conditional_ceilings("設定変更後は500Gに短縮")] == [500])
    t("★★「上位ST時は」は上位STの最中の話＝条件つきの天井にしない（「時」は設定変更だけ）★★（review408 の2）",
      conditional_ceilings("上位STの継続ゲーム数について。上位ST時は40Gから、20Gに短縮。") == []
      and [c9.get("amount") for c9 in conditional_ceilings("設定変更時は500Gに短縮。")] == [500])
    t("★★短縮前の数の但し書きが2語でなければ数を選ばない・条件つきの天井には原文の1文を控える★★（review408 の1）",
      conditional_ceilings("設定変更後は通常時の天井ゲーム数が1,500G（モードAの天井）から、1,000Gに短縮。") == []
      and [c9.get("amount") for c9 in conditional_ceilings("設定変更後は1,500G（液晶G数）から、1,000Gに短縮。")] == [1000]
      and "モードA限定で" in (conditional_ceilings("モードA限定で、設定変更後は1,000Gに短縮。")[0].get("sentence") or "")
      and "モードA限定で" in ((compare([{"url": "https://nana-press.com/st", "host": "nana-press.com", "ok": True,
                                         "ceilings": conditional_ceilings("モードA限定で、設定変更後は1,000Gに短縮。")}])
                              ["missing_benefit"] or [{}])[0].get("sentence") or ""))
    _t800a = from_condition_table("<table><tr><th>天井条件</th><td>AT間800G（前兆込み）</td></tr><tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _t800b = from_condition_table("<table><tr><th>天井条件</th><td>AT間800G（前兆を含む）</td></tr><tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _t600 = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G</td></tr><tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _r409 = compare([{"url": "https://nana-press.com/h1", "host": "nana-press.com", "ok": True, "ceilings": _t600},
                     {"url": "https://slopachi-quest.com/h1", "host": "slopachi-quest.com", "ok": True, "ceilings": _t600},
                     {"url": "https://chonborista.com/h1", "host": "chonborista.com", "ok": True, "ceilings": _t800a},
                     {"url": "https://pachiseven.jp/h1", "host": "pachiseven.jp", "ok": True, "ceilings": _t800b}])
    t("★★同じ区間のほかの候補に2語でない但し書きがあれば、2票の天井も機械は採らない（書き方の違いで反対票が割れても）★★（review409 の1）",
      _r409["adopted"] == [] and any(c9.get("amount") == 600 for nt9 in _r409["need_third"] for c9 in (nt9.get("candidates") or [])))
    _r409b = compare([{"url": "https://nana-press.com/h1", "host": "nana-press.com", "ok": True, "ceilings": _t600},
                      {"url": "https://slopachi-quest.com/h1", "host": "slopachi-quest.com", "ok": True, "ceilings": _t600},
                      {"url": "https://chonborista.com/h1", "host": "chonborista.com", "ok": True, "ceilings": _t800a}])
    _t800p = from_condition_table("<table><tr><th>天井条件</th><td>AT間800G+α（前兆を含む）</td></tr><tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _t800m = from_condition_table("<table><tr><th>天井条件</th><td>AT間800G（目安）</td></tr><tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _t800l = from_condition_table("<table><tr><th>天井条件</th><td>AT間800G（液晶G数）</td></tr><tr><th>天井恩恵</th><td>AT</td></tr></table>")
    _ok410 = True
    for _x9, _y9 in ((_t800a, _t800p), (_t800m, _t800l)):
        _r9 = compare([{"url": "https://nana-press.com/h1", "host": "nana-press.com", "ok": True, "ceilings": _t600},
                       {"url": "https://slopachi-quest.com/h1", "host": "slopachi-quest.com", "ok": True, "ceilings": _t600},
                       {"url": "https://chonborista.com/h1", "host": "chonborista.com", "ok": True, "ceilings": _x9},
                       {"url": "https://pachiseven.jp/h1", "host": "pachiseven.jp", "ok": True, "ceilings": _y9}])
        _ok410 = _ok410 and _r9["adopted"] == []
    t("★★反対票の束ね直しは +α の違い・但し書きなしの票の寄せ方も HEAD と同じに数える★★（review410 の1）", _ok410)
    _cz411 = conditional_ceilings("CZの継続ゲーム数について。設定変更後は40G（液晶G数）から、20Gに短縮。")
    t("★★条件つきの天井の原文には1つ前の文も添える（話題が前の文にあるとき2AIが読める）★★（review411 の1）",
      bool(_cz411) and "CZの継続ゲーム数について。" in (_cz411[0].get("sentence") or "")
      and "20Gに短縮" in (_cz411[0].get("sentence") or ""))
    t("★★束ね直しても反対票が1出典だけなら、2票の天井は今までどおり採る★★（review409 の1）",
      [c9.get("amount") for c9 in _r409b["adopted"]] == [600])
    t("★★「設定変更後、かつ、上位ST後は」も数を選ばない★★（review400 の1）",
      conditional_ceilings("設定変更後、かつ、上位ST後は、天井が500Gに短縮。") == []
      and sorted(c9.get("after_event") for c9 in conditional_ceilings("設定変更後 および 上位ST後は500Gに短縮。")) == ["上位ST", "設定変更"]
      and [c9.get("after_event") for c9 in conditional_ceilings("設定変更後は600Gで、上位ST後は400Gに短縮。")] == ["上位ST"])
    t("★★「設定変更後、かつ上位ST後は」も数を選ばない★★（review399 の1）",
      conditional_ceilings("設定変更後、かつ上位ST後は、天井が500Gに短縮。") == []
      and conditional_ceilings("設定変更後、および上位ST後は500Gに短縮。") == [])
    t("★★「設定変更後かつ上位ST後は」は途中の「上位ST後は」から読まない（数を選ばない）★★（review398 の1）",
      conditional_ceilings("設定変更後かつ上位ST後は、天井が500Gに短縮。") == []
      and [c9.get("after_event") for c9 in conditional_ceilings("設定変更後は600Gで、上位ST後は400Gに短縮。")] == ["上位ST"])
    t("★★条件語は「や」などで並ぶ形だけを2つの条件にする（「設定変更後を除き、上位ST後は」は上位ST後だけ）★★（review397 の1）",
      [(c9.get("amount"), c9.get("after_event")) for c9 in conditional_ceilings("設定変更後を除き、上位ST後は、天井が500Gに短縮。")]
      == [(500, "上位ST")]
      and sorted(c9.get("after_event") for c9 in conditional_ceilings("設定変更後や上位ST後は500Gに短縮。")) == ["上位ST", "設定変更"])
    t("★★「設定変更後は、天井が、500Gに短縮」のように読点をはさんでも500Gを採る★★（review396 の1）",
      [c9.get("amount") for c9 in conditional_ceilings("設定変更後は、天井が、500Gに短縮。")] == [500])
    t("★★短縮の文で、数の前に「天井が」以外の言葉（待ち時間が）があれば数を選ばない★★（review395 の2）",
      conditional_ceilings("設定変更後は天井を維持し、ボーナス当選までの待ち時間が32Gに短縮。") == []
      and [c9.get("amount") for c9 in conditional_ceilings("設定変更後は天井ゲーム数が500Gに短縮。")] == [500])
    t("★★「100G浅い値に短縮」の短縮幅を短縮後の天井にしない★★（review389 の1）",
      conditional_ceilings("設定変更後は通常時の天井ゲーム数が据え置きの場合より100G浅い値に短縮。") == [])
    t("★★「設定変更後は600G、上位ST後は400Gに短縮」の400Gを設定変更後に付けない★★（review389 の2）",
      [(c9.get("amount"), c9.get("after_event")) for c9 in conditional_ceilings("設定変更後は600G、上位ST後は400Gに短縮。")]
      == [(400, "上位ST")])
    t("★★「500G＋前兆5Gに短縮」の1桁の数も数える（数を選ばない）・「1,500Gに短縮」は1500G★★（review389 の3）",
      conditional_ceilings("設定変更後は500G＋前兆5Gに短縮。") == []
      and [c9.get("amount") for c9 in conditional_ceilings("設定変更後は1,500Gに短縮。")] == [1500])
    _tb_m = from_condition_table("<table><tr><th>天井条件</th><td>AT間600G（実戦上の目安）</td></tr>"
                                 "<tr><th>天井恩恵</th><td>AT</td></tr></table>")
    t("★★「実戦上の目安」と「液晶G数」は寄せずに割れたまま2AIへ（機械が目安か数え方かを推し量らない）★★（review389 の4・391 の2）",
      [c9.get("count_note") for c9 in _tb_m] == ["実戦上の目安"]
      and not compare([{"url": "https://nana-press.com/m", "host": "nana-press.com", "ok": True, "ceilings": _tb_m},
                       {"url": "https://slopachi-quest.com/m", "host": "slopachi-quest.com", "ok": True,
                        "ceilings": _tb_l}])["adopted"])
    t("★★「600G（液晶G数）から、500Gに短縮」は500Gを採る（読点をはさんでも）★★（review388 の2）",
      [c9.get("amount") for c9 in conditional_ceilings("設定変更後は600G（液晶G数）から、500Gに短縮。")] == [500])
    t("★★「通常時の天井が600G（液晶G数）から500Gに短縮」も500Gを採る★★（review387 の1）",
      [c9.get("amount") for c9 in conditional_ceilings("設定変更後は通常時の天井が600G（液晶G数）から500Gに短縮。")] == [500])
    t("★項目名の指紋は但し書きの原文で作る（液晶G数と液晶ゲーム数で前の名前を変えない）★",
      ceiling_field({**_L, "count_note": "液晶G数"}) != ceiling_field({**_L, "count_note": "液晶ゲーム数"}))
    _tb9 = ('<table><tr><th>天井条件</th><td>通常時600G（%s）</td></tr><tr><th>天井恩恵</th><td>ボーナス</td></tr></table>')
    _ca9 = from_condition_table(_tb9 % "液晶G数")
    _cb9 = from_condition_table(_tb9 % "実G数")
    t("★★「天井条件」の表の値の括弧（液晶G数・実G数）を但し書きとして残し、別の天井と数える★★（review383 の1）",
      len(_ca9) == 1 and len(_cb9) == 1 and _ca9[0]["count_note"] == "液晶G数" and _key(_ca9[0]) != _key(_cb9[0])
      and from_condition_table(_tb9 % "目安")[0]["count_note"] == "目安"
      and from_condition_table(_tb9 % "液晶表示")[0]["count_note"] == "液晶表示")
    _pg9 = lambda u9, n9, pa9=False: {"url": u9, "host": u9.split("/")[2], "ok": True, "ceilings": [
        {**from_condition_table(_tb9 % n9)[0], "plus_alpha": pa9}]}
    _r9 = compare([_pg9("https://nana-press.com/q", "液晶表示"), _pg9("https://slopachi-quest.com/q", "実G数")])
    t("★★「液晶表示」と「実G数」の600Gを2出典の一致にしない★★（review384 の1）", not _r9["adopted"])
    _r10 = compare([{"url": "https://nana-press.com/p", "host": "nana-press.com", "ok": True,
                     "ceilings": [{**from_condition_table(_tb9 % "目安")[0], "count_note": "", "plus_alpha": True}]},
                    _pg9("https://slopachi-quest.com/p", "液晶G数")])
    t("★★片方だけ但し書きのある票へ寄せても+αを落とさない★★（review384 の3）",
      len(_r10["adopted"]) == 1 and _r10["adopted"][0]["plus_alpha"] is True)
    _cA = conditional_ceilings("設定変更後は428G(液晶G数)に短縮される。")
    _cB = conditional_ceilings("設定変更後は428Gに短縮される。")
    _mb9 = compare([{"url": "https://nana-press.com/x", "host": "nana-press.com", "ok": True, "ceilings": _cA},
                    {"url": "https://slopachi-quest.com/x", "host": "slopachi-quest.com", "ok": True, "ceilings": _cB}])["missing_benefit"]
    t("★★恩恵の無い天井も、片方だけ但し書きのある票は1つの問いに寄せる（2出典）★★（エージェントの指摘）",
      len(_mb9) == 1 and len(_mb9[0]["urls"]) == 2
      and ceiling_field({k9: x9 for k9, x9 in _cA[0].items() if k9 != "count_note"}) in _mb9[0]["old_fields"])
    t("★★設定変更後の天井の括弧も原文のまま残す★★（2026-12-12・review391）",
      conditional_ceilings("設定変更後は428G(目安)に短縮される。")[0]["count_note"] == "目安" and _cA[0]["count_note"] == "液晶G数")
    _r11 = compare([{"url": "https://nana-press.com/y", "host": "nana-press.com", "ok": True,
                     "ceilings": from_condition_table(_tb9 % "液晶G数")},
                    {"url": "https://slopachi-quest.com/y", "host": "slopachi-quest.com", "ok": True,
                     "ceilings": from_condition_table(_tb9 % "液晶上のゲーム数")}])
    t("★★名簿に無い書き方（液晶上のゲーム数）は液晶と推し量らず、割れたまま2AIへ回す★★（review388 の1）",
      not _r11["adopted"] and bool(_r11["need_third"]))
    _tp9 = from_text_pairs("天井突入条件 通常時600G（実G数）消化 天井恩恵 ボーナスに当選。")
    t("★★表になっていない並びの値の括弧も但し書きとして残す★★（review383 の1）",
      len(_tp9) == 1 and _tp9[0]["count_note"] == "実G数")
    t("★★項目名の指紋は但し書きの空白と全角・半角をそろえる（「液晶 G数」と「液晶G数」は同じ名前）★★（review383 の4）",
      ceiling_field({"kind": "GAME", "amount": 600, "counted": "通常時", "count_note": "液晶 G数"})
      == ceiling_field({"kind": "GAME", "amount": 600, "counted": "通常時", "count_note": "液晶G数"}))
    _ce2 = [{"kind": "GAME", "amount": 600, "counted": "AT間", "benefit": "AT", "certainty": "", "count_note": n9}
            for n9 in ("液晶G数", "実G数")]
    _seen2 = {(c9["kind"], c9["amount"], c9.get("counted"), c9.get("benefit"), c9.get("certainty"),
               _counter_word(c9.get("count_note"))) for c9 in _ce2}
    t("★★ページ内の重複判定で、液晶600Gと実600Gを別の天井として残す★★（review381 の1）", len(_seen2) == 2)
    import inspect as _insp_rp
    t("　（配線）read_page の重複判定の鍵に但し書きが入っている",
      "_counter_word(c.get(\"count_note\")))" in _insp_rp.getsource(read_page))
    _M1 = {"kind": "GAME", "amount": 600, "unit": "G", "counted": "通常時", "after_event": "設定変更",
           "role": "CONDITIONAL", "phase": "通常時", "count_note": "液晶 G数", "raw": ""}
    _M2 = {**_M1, "count_note": "液晶ゲーム数"}
    _mbs = compare([{"url": "https://nana-press.com/m", "host": "nana-press.com", "ok": True, "ceilings": [_M2]},
                    {"url": "https://slopachi-quest.com/m", "host": "slopachi-quest.com", "ok": True, "ceilings": [_M1]}]
                   )["missing_benefit"]
    t("★★出典の順番によらず、どちらの原文の但し書きから作った項目名も問いに残す★★（review379 の2）",
      len(_mbs) == 1 and {ceiling_field(_M1), ceiling_field(_M2)} <= ({_mbs[0]["field"]} | set(_mbs[0].get("old_fields") or [])))
    _pz = {"url": "https://nana-press.com/z", "host": "nana-press.com", "ok": True,
           "ceilings": [_L, {**_L, "amount": 800, "count_note": "前兆込み"}]}
    _rz = compare([_pz, _pb])
    t("★★採った天井と但し書き（前兆込み）の違う別の天井も2AIへの問いにする★★（review376 の5 を 2026-12-12・review391 で改めた）",
      any("但し書き" in str(nt.get("why")) and any(c9.get("amount") == 800 for c9 in (nt.get("candidates") or []))
          for nt in _rz["need_third"]))
    _ad6 = next(x for x in _rc["adopted"] if x.get("amount") == 600)
    t("★★採った天井に読んだ先と項目名の候補を残す（読み違いの控えで材料から外すため）★★（review381 の4）",
      set(_ad6.get("_urls") or []) == {"https://nana-press.com/c", "https://slopachi-quest.com/c"}
      and ceiling_field(_L) in (_ad6.get("_fields") or []))
    t("★★採った天井の項目名の候補に、但し書きなしの前の名前を入れない★★（review382 の1＝その控えで液晶600Gまで材料から消えた）",
      ceiling_field({k9: x9 for k9, x9 in _L.items() if k9 != "count_note"}) not in (_ad6.get("_fields") or []))
    # ★★候補を寄せても、寄せた側の読んだ先（URL）を残す★★（Codex review375 の6）
    _U1 = {**_L, "count_note": "液晶G数"}
    _U2 = {**_L, "count_note": ""}
    _rd = compare([{"url": "https://nana-press.com/d", "host": "nana-press.com", "ok": True, "ceilings": [_U1]},
                   {"url": "https://pachiseven.jp/d", "host": "pachiseven.jp", "ok": True, "ceilings": [_U2]},
                   {"url": "https://slopachi-quest.com/d", "host": "slopachi-quest.com", "ok": True,
                    "ceilings": [{**_L, "amount": 900, "count_note": ""}]},
                   {"url": "https://chonborista.com/d", "host": "chonborista.com", "ok": True,
                    "ceilings": [{**_L, "amount": 900, "count_note": ""}]}])
    t("★★但し書きの無い票を但し書きつきへ寄せても、その票の読んだ先を問いの候補に残す★★",
      any("https://pachiseven.jp/d" in (c.get("urls") or [])
          for nt in _rd["need_third"] for c in (nt.get("candidates") or [])))
    E = {**B, "host": "nana-press.com"}
    t("★同じ運営元の2ページを2票と数えない★", not compare([A, E])["adopted"])
    t("　機種が違うページの内容は混ぜない",
      not compare([{**A, "ok": False}, B])["adopted"])


    mk = lambda h, cnt: {"url": "https://" + h + "/x", "host": h, "ok": True,
                         "ceilings": [{"kind": "GAME", "amount": 1200, "unit": "G",
                                       "counted": cnt, "benefit": "AT",
                                       "certainty": "PLAIN", "raw": ""}]}
    t("★★『通常時1200G』と『AT間1200G』を同じ天井にしない★★（実際に起きた値漏れ）",
      not compare([mk("nana-press.com", "通常時"), mk("chonborista.com", "AT間")])["adopted"])
    _r = compare([mk("chonborista.com", None), mk("nana-press.com", "通常時")])
    t("★★片方が条件を書いていないだけなら、条件つきの方を残す★★（条件を消さない）",
      len(_r["adopted"]) == 1 and _r["adopted"][0]["counted"] == "通常時")
    t("　その場合も2出典ぶんの票として数える",
      len(_r["adopted"][0]["sources"]) == 2)

    # ★★Codex56回目★★
    mk3 = lambda h: {"url": "https://" + h + "/x", "host": h, "ok": True,
                     "ceilings": [
                         {"kind": "GAME", "amount": 800, "unit": "G",
                          "counted": "通常時", "benefit": "AT",
                          "certainty": "PLAIN", "raw": ""},
                         {"kind": "GAME", "amount": 1200, "unit": "G",
                          "counted": "AT間", "benefit": "AT",
                          "certainty": "PLAIN", "raw": ""}]}
    r56 = compare([mk3("nana-press.com"), mk3("chonborista.com")])
    t("★★数える対象が違う2つのG数天井は、両方2出典一致なら両方採る★★"
      "（kindだけで束ねると互いを食い違い扱いにして全部落とした・Codex56回目）",
      len(r56["adopted"]) == 2
      and {c["counted"] for c in r56["adopted"]} == {"通常時", "AT間"})
    F = {**B, "url": "https://p-town.dmm.com/z", "host": "p-town.dmm.com",
         "ceilings": [{"kind": "GAME", "amount": 1500, "unit": "G",
                       "counted": None, "benefit": "AT", "raw": ""}]}
    t("★★2票一致でも反対票が1票あれば採らない★★（Codex56回目）",
      not compare([A, B, F])["adopted"])
    _g = globals()
    _real_fs, _real_ft = from_sentences, from_table
    _real_get, _real_pim = _w._get, _mc.page_is_machine
    try:
        _g["from_sentences"] = lambda text: [
            {"kind": "GAME", "amount": 1200, "unit": "G", "counted": "通常時",
             "benefit": "AT", "certainty": "PLAIN", "raw": ""},
            {"kind": "GAME", "amount": 1200, "unit": "G", "counted": "AT間",
             "benefit": "AT", "certainty": "PLAIN", "raw": ""}]
        _g["from_table"] = lambda lines: []
        # ★偽の取得役にも本番の約束を守らせる★（2026-08-17・台帳#393）
        #   本番の _get は到達先（LAST_FINAL_URL）を必ず残す。
        #   残さない偽物では、取得の器（fetched_page）を通らない。
        def _fake_get(u, timeout=20):
            _w.LAST_FINAL_URL["url"] = u
            return "<title>x</title><body>天井</body>"
        _w._get = _fake_get
        _mc.page_is_machine = lambda *a, **k: (True, "OK")
        _p56 = read_page("https://nana-press.com/1", "L試験機")
        t("★★同じG数で数える対象が違う天井を、ページ内で両方残す★★"
          "（(kind, amount)の重複判定で片方が消えていた・Codex56回目）",
          len(_p56["ceilings"]) == 2)
        # ★同じ(kind,amount,counted)で恩恵だけ違う併記＝ページ内の反対情報★
        _g["from_sentences"] = lambda text: [
            {"kind": "GAME", "amount": 1200, "unit": "G", "counted": "通常時",
             "benefit": "AT", "certainty": "PLAIN", "raw": ""},
            {"kind": "GAME", "amount": 1200, "unit": "G", "counted": "通常時",
             "benefit": "CZ", "certainty": "PLAIN", "raw": ""}]
        _p57 = read_page("https://nana-press.com/1", "L試験機")
        t("★★恩恵違いの併記を先着順で消さない★★"
          "（片方が消えると反対票規則が働かず誤採用できた・Codex57回目）",
          len(_p57["ceilings"]) == 2)
        _pB = {"url": "https://chonborista.com/y", "host": "chonborista.com",
               "ok": True,
               "ceilings": [{"kind": "GAME", "amount": 1200, "unit": "G",
                             "counted": "通常時", "benefit": "AT",
                             "certainty": "PLAIN", "raw": ""}]}
        _p57["ok"] = True
        # ★2026-08-06・運営者決定で方針が変わった★
        #   以前は「3つ目が違うことを書いていたら全部保留」だった。
        #   いまは「2出典が合致したら採用」。★引き換えに手放したもの★＝
        #   1つの出典が2通りの恩恵を併記している時、もう片方と一致した方を
        #   採る（併記のもう一方は others に残して追えるようにする）。
        _got57 = compare([_p57, _pB])["adopted"]
        t("★★2出典が合致した側を採る★★（併記のもう一方は記録に残す）",
          len(_got57) == 1 and _got57[0]["benefit"] == "AT"
          and any(o["benefit"] == "CZ" for o in _got57[0].get("others") or []))
    finally:
        _g["from_sentences"], _g["from_table"] = _real_fs, _real_ft
        _w._get, _mc.page_is_machine = _real_get, _real_pim
    # ★スルー天井★（2026-08-06。両名鑑が書いているのに拾えていなかった）
    TH = ("▼CZスルー回数天井 CZでAT非当選が最大6回続くと天井到達。"
          "到達時は次回(最大7回目)のCZでATに当選する。")
    got = [g for g in from_sentences(TH) if g["kind"] == "THROUGH"]
    t("★★スルー天井を採れる★★（CZ6回スルー）",
      got and all(g["amount"] == 6 for g in got))
    t("★★「N回目で確定」は (N-1) スルーとして採る★★（数え方の取り違え防止）",
      [g["amount"] for g in from_sentences("7回目のCZでAT当選確定")
       if g["kind"] == "THROUGH"] == [6])
    t("★★掲示板の書き込みは読まない★★（推測や誤りが混じる）",
      not [g for g in from_sentences(
          "本文です。" + chr(10) + "掲示板" + chr(10)
          + "7回目のCZでAT当選だと思います") if g["kind"] == "THROUGH"])
    t("★★目次と本当の掲示板が両方あっても、本文は落とさない★★"
      "（語ごとの最後を集めて最小を取ると本文ごと落ちた・Codex123回目）",
      [g["amount"] for g in from_sentences(
          "掲示板" + chr(10) + "口コミ" + chr(10) + TH + chr(10)
          + "掲示板" + chr(10) + "7回目だと思う")
       if g["kind"] == "THROUGH"] == [6])
    t("★★逆の意味・実績・N回目スルーは採らない★★（Codex123回目・再現した）",
      not from_sentences("CZ7回目でもAT非当選")
      and not from_sentences("7回目のCZでATに当選した")
      and not from_sentences("CZ7回目のスルーで天井"))
    t("　保証の言い方があるものは採る",
      [g["amount"] for g in from_sentences("CZ7回目は天井なので必ずAT当選")
       if g["kind"] == "THROUGH"] == [6])
    t("　1回目・21回目のような数え方は採らない",
      not [g for g in from_sentences("1回目で当選") if g["kind"] == "THROUGH"])
    # ★★保証の言葉が別の「回目」に付いていたら採らない★★（2026-09-26・台帳#716）
    #   ★実データで誤読して記事に出した★＝DMM「彼女、お借りします」の
    #   当選契機の並びを天井と読み、★3スルー★として公開してしまった。
    t("★★保証の言葉が別の『回目』に付いていたら採らない★★"
      "（★これで当選契機の並びを天井と読み、3スルーを公開した★）",
      not [g for g in from_sentences(
          "当選契機 1Gレンチャンス成功4回目・8回目など ※8回目は当選濃厚")
          if g["kind"] == "THROUGH"])
    t("　（対照）同じ回目に保証が付いていれば、今までどおり採る",
      [g["amount"] for g in from_sentences("CZ4回目は当選濃厚")
       if g["kind"] == "THROUGH"] == [3])
    # ★★恩恵の分からないスルー天井は採らない／黙って消さない★★
    #   （2026-09-27・台帳#717・Codexの指摘1と3）
    #   ★直す前はスルーだけこの決まりから外れており、
    #     「恩恵：」が空の天井が読者に出た★（彼女、お借りします）。
    #   ★★試験は本物の読み取りを通す★★＝前に書いた試験は
    #   `benefit="AT当選"` の票を**手で作って**いたが、読み取りは
    #   スルー天井の恩恵を採れないので、★実際には通らない道を採点していた★（罠①）。
    _TH2 = "▼CZスルー回数天井 CZでAT非当選が最大6回続くと天井到達。"
    _th_pages = [{"ok": True, "host": h, "ceilings": from_sentences(_TH2)}
                 for h in ("chonborista.com", "nana-press.com")]
    _th_got = compare(_th_pages)
    t("★★恩恵が分からないスルー天井は採らない★★"
      "（★到達して何が起きるか分からない天井が読者に出ていた★）",
      not [c for c in (_th_got.get("adopted") or [])
           if c.get("kind") == "THROUGH"])
    t("★★黙って消さず、2AIへ渡す列に残す★★"
      "（★消すだけだと、回数は読めているのにその天井が永久に欠落する★）",
      [(m["kind"], m["amount"], m.get("counted"))
       for m in (_th_got.get("missing_benefit") or [])] == [("THROUGH", 6, "CZ")]
      and all("恩恵" in m["why"] for m in _th_got["missing_benefit"]))
    t("　G数天井は今までどおり（恩恵が無ければ採らず、こちらの列に残る）",
      not [c for c in (compare([
          {"ok": True, "host": h,
           "ceilings": [{"kind": "GAME", "amount": 1000, "unit": "G",
                         "counted": "通常時", "benefit": "", "certainty": "",
                         "plus_alpha": False}]}
          for h in ("chonborista.com", "nana-press.com")]).get("adopted") or [])
           if c.get("kind") == "GAME"])
    # ★恩恵が読めた天井は、今までどおり採る★（落としすぎていないか）
    _ok_pages = [{"ok": True, "host": h,
                  "ceilings": [{"kind": "GAME", "amount": 1000, "unit": "G",
                                "counted": "通常時", "benefit": "ボーナス当選",
                                "certainty": "", "plus_alpha": False}]}
                 for h in ("chonborista.com", "nana-press.com")]
    t("　（対照）恩恵が読めていれば、今までどおり採る",
      len(compare(_ok_pages).get("adopted") or []) == 1
      and not (compare(_ok_pages).get("missing_benefit") or []))
    # ★★候補ごとに別の項目名になる★★（2026-09-27・Codexの指摘）
    #   ★同じ名前だと、2つ目を記録したときに1つ目と既存の記録を消す★。
    t("★★天井が2つあれば、記録の項目名も2つに分かれる★★"
      "（★同じ名前だと、あとの答えが前の答えを消す★）",
      ceiling_field({"kind": "THROUGH", "counted": "CZ", "amount": 6}
                    ).startswith("ceiling#through-cz-6-")
      and len({ceiling_field({"kind": "THROUGH", "counted": c, "amount": 4})
               for c in ("ボーナス", "REG", "BIG")}) == 3
      # ★英数字が1字も残らない名前どうしでも分かれる★
      #   （「ボーナス」も「強チェリー」も、落とすと同じ名前になる）
      and len({ceiling_field({"kind": "THROUGH", "counted": c, "amount": 4})
               for c in ("ボーナス", "強チェリー")}) == 2)
    t("　同じ天井なら毎回同じ項目名（記録を探せなくならない）",
      ceiling_field({"kind": "THROUGH", "counted": "ボーナス", "amount": 4})
      == ceiling_field({"kind": "THROUGH", "counted": "ボーナス", "amount": 4}))
    # ★★身元の11項目すべてで分かれる★★（2026-09-27・Codexの指摘）＝
    #   ★直す前は kind・counted・amount の3つだけ★だったので、
    #   `compare()` が別候補と見るのにモードだけ違う2件は同じ項目名になり、
    #   2件目の記録が1件目を消していた。
    _base_f = _atom("GAME", 999, "G", counted="通常時")
    for _fld, _val in (("mode", "特殊モード"), ("phase", "AT中"),
                       ("count_note", "液晶G数"), ("role", "CONDITIONAL"),
                       ("after_event", "設定変更"), ("certainty", "LIKELY"),
                       ("unit", "pt")):
        t(f"　身元の『{_fld}』が違えば項目名も違う",
          ceiling_field(_base_f)
          != ceiling_field({**_base_f, _fld: _val}))
    t("★★問いにも身元が残る★★（★項目名だけ分けても、どの天井の話か読めない★）",
      ceiling_ident({**_base_f, "mode": "特殊モード", "count_note": "液晶G数"})
      == {"モード": "特殊モード", "数え方の但し書き": "液晶G数",
          "出どころの役割": "TABLE"}
      and "モード" not in ceiling_ident(_base_f))
    # ★★記録する値に入れる項目は、取り込みが見る顔ぶれを全部覆う★★
    #   （2026-09-27・Codexの指摘）＝案内から漏れた項目は、
    #   ★項目名が別でも値が同じに見えて、2件目が取り込みで捨てられる★。
    import confirmed_values as _cv_f
    _rich = _atom("GAME", 999, "G", counted="通常時", count_note="液晶G数",
                  mode="特殊モード", after_event="設定変更")
    t("★★案内が並べる項目は、取り込みが見る顔ぶれを漏らさない★★"
      "（★漏れた項目は、2件目が黙って捨てられる原因になる★）",
      {k for k in _cv_f.ceiling_box_fields()
       if _rich.get(k) not in (None, "", False)}
      <= set(ceiling_record_fields(_rich)))
    t("　読めていない項目は並べない（空の項目を記録させない）",
      "after_event" not in ceiling_record_fields(
          _atom("GAME", 999, "G", counted="通常時")))
    # ★モードだけ違う2件を、本物の読み取りと同じ形で通す★
    _mb_two = compare([
        {"ok": True, "host": h, "url": f"https://{h}/zz/3/", "ceilings": [
            _atom("GAME", 999, "G", counted="通常時", benefit=""),
            _atom("GAME", 999, "G", counted="通常時", benefit="",
                  mode="特殊モード")]}
        for h in ("chonborista.com", "nana-press.com")]).get(
            "missing_benefit") or []
    t("　モードだけ違う2件も、別の項目名で2AIへ届く",
      len(_mb_two) == 2
      and len({m["field"] for m in _mb_two}) == 2
      and any(m.get("ident", {}).get("モード") == "特殊モード"
              for m in _mb_two))

    # ★CZ名で突き合わせる★（2026-08-06・運営者の指摘から）
    t("★★『CZ＝〇〇』と書いてある名前だけを拾う★★",
      cz_names_in_page("CZ「関所チャレンジ」に突入") == {"関所チャレンジ"}
      and cz_names_in_page("あっぱれチャンスへ移行") == set())
    t("★★独立2出典が同じ名前をCZだと書いた時だけ採る★★",
      verified_cz_names([
          {"ok": True, "host": "chonborista.com", "cz_names": {"関所チャレンジ"}},
          {"ok": True, "host": "nana-press.com", "cz_names": {"関所チャレンジ"}}])
      == ["関所チャレンジ"]
      and verified_cz_names([
          {"ok": True, "host": "chonborista.com", "cz_names": {"関所チャレンジ"}}]) == [])
    t("★★確かめていない名前は寄せない★★（別のCZと取り違えない）",
      apply_cz_aliases([{"kind": "THROUGH", "counted": "真剣チャレンジ"}],
                       ["関所チャレンジ"])[0]["counted"] == "真剣チャレンジ")
    t("　確かめた名前は CZ に寄せる（元の書き方も残す）",
      apply_cz_aliases([{"kind": "THROUGH", "counted": "関所チャレンジ"}],
                       ["関所チャレンジ"])[0]["counted"] == "CZ")
    t("★★『Nスルー後M回目』は数が合う時だけ採る★★",
      [g["amount"] for g in from_sentences("関所チャレンジ6スルー後、7回目の関所チャレンジで勝率が100%となる。")
       if g["kind"] == "THROUGH"] == [6]
      and not [g for g in from_sentences("関所チャレンジ6スルー後、9回目の関所チャレンジ")
               if g["kind"] == "THROUGH"])

    # ★Codex124回目の指摘★
    t("★★CZが2種類あるページからは寄せない★★（別のCZを2票にしない）",
      apply_cz_aliases([{"kind": "THROUGH", "counted": "関所チャレンジ"}],
                       ["関所チャレンジ", "真剣チャレンジ"])[0]["counted"]
      == "関所チャレンジ"
      and apply_cz_aliases([{"kind": "THROUGH", "counted": "関所チャレンジ"}],
                           ["関所チャレンジ"],
                           page_names={"関所チャレンジ", "真剣チャレンジ"}
                           )[0]["counted"] == "関所チャレンジ")
    t("★★CZ名の誤認を防ぐ★★（括弧必須・打ち消し・接尾辞）",
      cz_names_in_page("CZ中は小役チャンスアップ") == set()
      and cz_names_in_page("非CZ「関所チャレンジ」") == set()
      and cz_names_in_page("CZ「関所チャレンジ」ではない。") == set()
      and cz_names_in_page("CZ「関所チャレンジ」に突入。") == {"関所チャレンジ"})
    t("★★打ち消しは文の最後まで見る★★（『天井ではない』が素通りしていた）",
      not [g for g in from_sentences("CZ7回目は天井ではない。")
           if g["kind"] == "THROUGH"])
    t("★★『非当選が続くと天井』は打ち消しではない★★"
      "（打ち消し扱いにして正しい出典を1つ失っていた・自分の試験で発覚）",
      [g["amount"] for g in from_sentences("CZでAT非当選が最大6回続くと天井到達。")
       if g["kind"] == "THROUGH"] == [6])

    # --- ★出典が「通常時の天井」と書いた文だけ採る★（2026-08-06・Codex138回目）
    EX1 = ("「Lワールドダイスター」のボーナス天井は通常時999G+αで、"
           "到達時はボーナスに当選。設定変更後や上位ST後は600G+αに短縮される。")
    g1 = explicit_ceilings(EX1)
    t("★★『天井は通常時999G+αで、到達時は…に当選』を読める★★",
      len(g1) == 1 and g1[0]["amount"] == 999 and g1[0]["plus_alpha"]
      and g1[0]["role"] == "EXPLICIT_CEILING" and g1[0]["phase"] == "通常時"
      and g1[0]["benefit"] == "ボーナス")
    EX2 = "通常時を最大999G+α消化で天井到達。到達後はボーナスに当選する。"
    g2 = explicit_ceilings(EX2)
    t("　『通常時を最大999G+α消化で天井到達。到達後は…に当選』も読める",
      len(g2) == 1 and g2[0]["amount"] == 999 and g2[0]["plus_alpha"])
    c1 = conditional_ceilings(EX1)
    t("★★条件つきは条件ごとに別の1件にする★★（設定変更後と上位ST後を混ぜない）",
      len(c1) == 2 and {x["after_event"] for x in c1} == {"設定変更", "上位ST"}
      and all(x["role"] == "CONDITIONAL" and x["amount"] == 600 for x in c1))
    t("★★条件つきの恩恵を勝手に決めない★★（書いていなければ空のまま）",
      all(not x["benefit"] for x in c1))
    t("★★条件つきを通常時の天井と同じ票にしない★★",
      _key(g1[0]) != _key(c1[0]) and _base_key(g1[0]) != _base_key(c1[0]))
    p999 = _atom("GAME", 999, "G", role="EXPLICIT_CEILING", phase="通常時",
                 benefit="ボーナス", plus_alpha=True)
    p999n = _atom("GAME", 999, "G", role="EXPLICIT_CEILING", phase="通常時",
                  benefit="ボーナス", plus_alpha=False)
    t("★★『999G』と『999G+α』は同じ票として数える★★"
      "（2026-08-06・運営者決定。出典ごとの書き方の違いにすぎない）",
      _key(p999) == _key(p999n))
    _mix = compare([{"ok": True, "host": "chonborista.com", "ceilings": [p999]},
                    {"ok": True, "host": "nana-press.com",
                     "ceilings": [p999n]}])["adopted"]
    t("★★表示は深い側（+α付き）にそろえる★★（早く打ち始める事故を防ぐ）",
      len(_mix) == 1 and _mix[0]["plus_alpha"] is True)
    # ★出典の並び順で+αが消えないか★（2026-08-07・台帳#248。
    #   票のまとめ先が「最初に来た1件」だったので、+α無しが先に来ると消えていた）
    _rev = compare([{"ok": True, "host": "chonborista.com", "ceilings": [p999n]},
                    {"ok": True, "host": "nana-press.com",
                     "ceilings": [p999]}])["adopted"]
    t("★★+α無しが先に来ても+αは消えない★★（並び順に左右されない）",
      len(_rev) == 1 and _rev[0]["plus_alpha"] is True)
    _both = compare([{"ok": True, "host": "chonborista.com", "ceilings": [p999n]},
                     {"ok": True, "host": "nana-press.com",
                      "ceilings": [p999n]}])["adopted"]
    t("　どちらも+α無しなら、+αを足さない（無い物を書かない）",
      len(_both) == 1 and _both[0]["plus_alpha"] is False)
    mode799 = _atom("GAME", 799, "G", role="TABLE", phase="通常時", mode="特殊",
                    benefit="ボーナス")
    max799 = _atom("GAME", 799, "G", role="EXPLICIT_CEILING", phase="通常時",
                   benefit="ボーナス")
    t("★★『特殊モードの799G』と『通常時の天井799G』を同じ票にしない★★",
      _key(mode799) != _key(max799) and _base_key(mode799) != _base_key(max799))
    t("　打ち消しの文からは採らない",
      explicit_ceilings("天井は通常時999G+αではない。") == []
      and conditional_ceilings("設定変更後は600G+αに短縮されるわけではない。") == [])

    # ★登録されていない発行者は票に数えない★（2026-08-09・依頼127・台帳#291）
    #   source-registry の方針は default deny。以前は未登録ホストが
    #   そのまま1票になっており、知らないサイト2つの一致で採用できた。
    _unk = [{"ok": True, "host": "shiranai-a.example", "ceilings": [
                _atom("GAME", 999, "G", role="EXPLICIT_CEILING",
                      phase="通常時", counted="通常時", benefit="AT")]},
            {"ok": True, "host": "shiranai-b.example", "ceilings": [
                _atom("GAME", 999, "G", role="EXPLICIT_CEILING",
                      phase="通常時", counted="通常時", benefit="AT")]}]
    t("★★登録されていないサイト2つが一致しても採らない★★（default deny）",
      compare(_unk)["adopted"] == [])

    t("★★恩恵が分からない天井は採らない★★（到達して何が起きるか不明のまま載せない）",
      compare([{"ok": True, "host": "chonborista.com", "ceilings": [
          _atom("GAME", 650, "G", role="CONDITIONAL", after_event="設定変更")]},
          {"ok": True, "host": "nana-press.com", "ceilings": [
              _atom("GAME", 650, "G", role="CONDITIONAL",
                    after_event="設定変更")]}])["adopted"] == [])
    t("★★同じ事実なら、表から採っても文から採っても同じ票になる★★"
      "（役割を鍵に入れた時に採れなくなった事故の再発防止）",
      _key(_atom("GAME", 1200, "G", role="EXPLICIT_CEILING", phase="通常時",
                 counted="通常時", benefit="AT"))
      == _key(_atom("GAME", 1200, "G", role="EXPLICIT_CEILING", phase="通常時",
                    counted="通常時", benefit="AT")))

    _u = _atom("GAME", 1200, "G", role="EXPLICIT_CEILING", benefit="AT")
    _q = _atom("GAME", 1200, "G", role="EXPLICIT_CEILING", phase="通常時",
               counted="通常時", benefit="AT")
    t("★★片方が「通常時」と書いていないだけなら、同じ天井として寄せられる★★"
      "（実データで1200G天井を落とした事故の再発防止）",
      _base_key(_u) == _base_key(_q) and _key(_u) != _key(_q))

    CT = ("<h3>天井</h3><table>"
          "<tr><th>天井条件</th><td>通常時999G+α消化</td></tr>"
          "<tr><th>天井恩恵</th><td>ボーナスに当選</td></tr></table>")
    ct = from_condition_table(CT)
    t("★★『天井条件／天井恩恵』の形も読める★★（DMMぱちタウンの書き方）",
      len(ct) == 1 and ct[0]["amount"] == 999 and ct[0]["plus_alpha"]
      and ct[0]["counted"] == "通常時" and ct[0]["benefit"] == "ボーナス")
    t("　恩恵が取れない表からは採らない",
      from_condition_table("<table><tr><th>天井条件</th>"
                           "<td>通常時999G+α消化</td></tr></table>") == [])
    t("★★『天井条件』の値が数だけでない時は採らない★★",
      from_condition_table("<table><tr><th>天井条件</th>"
                           "<td>モードにより異なる</td></tr>"
                           "<tr><th>天井恩恵</th><td>ボーナス</td></tr>"
                           "</table>") == [])

    def _pg(host, cs):
        return {"ok": True, "host": host, "ceilings": cs}
    _plain = _atom("GAME", 1000, "G", role="EXPLICIT_CEILING", phase="通常時",
                   counted="通常時", benefit="AT")
    _noted = _atom("GAME", 1000, "G", role="EXPLICIT_CEILING", phase="通常時",
                   counted="通常時", count_note="液晶G数", benefit="AT")
    _other = _atom("GAME", 1000, "G", role="EXPLICIT_CEILING", phase="通常時",
                   counted="通常時", count_note="内部G数", benefit="AT")
    got = compare([_pg("chonborista.com", [_plain]),
                   _pg("nana-press.com", [_noted])])["adopted"]
    t("★★片方だけが数え方の但し書きを書いていても、同じ天井として数える★★"
      "（実データで1票ずつに割れて届かなかった）",
      len(got) == 1 and got[0]["count_note"] == "液晶G数")
    t("★★但し書きが両方にあって中身が違えば寄せない★★（液晶G数と内部G数は別物）",
      compare([_pg("chonborista.com", [_noted]),
               _pg("nana-press.com", [_other])])["adopted"] == [])
    t("　括弧の但し書きつきの文も読める",
      explicit_ceilings("通常時を最大1000G+α消化(液晶G数)で天井到達。"
                        "到達後はATに当選する。")[0]["count_note"] == "液晶G数")
    t("★★『天井突入条件』の表と、※の短縮の但し書きも読める★★",
      from_condition_table(
          "<table><tr><th>天井突入条件</th>"
          "<td>通常時999G+α消化 ※設定変更と上位AT後は600G+αに短縮</td></tr>"
          "<tr><th>天井恩恵</th><td>ボーナスに当選</td></tr></table>"
      )[0]["amount"] == 999)
    t("★★意味を変える但し書きは切り離さない★★（短縮の話だけ切る）",
      from_condition_table(
          "<table><tr><th>天井突入条件</th>"
          "<td>通常時999G+α消化 ※有利区間リセット時のみ</td></tr>"
          "<tr><th>天井恩恵</th><td>ボーナスに当選</td></tr></table>") == [])

    t("★★『通常時を最大N消化で…に当選』も読める★★（天井到達の語が無い形）",
      explicit_ceilings("通常時を最大1000G+α消化でボーナスに当選")[0]["amount"]
      == 1000)
    _tp = from_text_pairs("天井突入条件 通常時1000G+α消化 "
                          "※設定変更時は650G+αに短縮 天井恩恵 ボーナスに当選 リセット仕様")
    t("★★表になっていない『天井突入条件 … 天井恩恵 …』も読める★★"
      "（DMMぱちタウンは表タグを使っていない）",
      len(_tp) == 1 and _tp[0]["amount"] == 1000 and _tp[0]["plus_alpha"]
      and _tp[0]["benefit"] == "ボーナス")
    t("★★箇条書きで2つ並ぶ形は読まない★★（どれとどれが対か決められない）",
      from_text_pairs("天井突入条件 1.FB間最大1000G消化 2.FBスルー最大3回 "
                      "天井恩恵 1.FB当選 2.初回勝利濃厚") == [])
    t("　「最大」が付く値も読める",
      _COND_VALUE.match("最大1000G+α") is not None
      and _COND_VALUE.match("通常時999G+α消化") is not None)

    # --- ★「読めなかった」と「まだ世に出ていない」を分ける★（台帳#649） ---
    t("★天井の話が無ければ何も言わない★",
      ceiling_gap_reason(["機械割97.8%"]) == "")
    t("★★出典が「調査中」なら、2AIに読ませない★★"
      "（値の無い原文を、毎晩4機種ぶん読み直していた）",
      ceiling_gap_reason(["天井突入条件", "調査中"]) == NOT_PUBLISHED)
    t("★★見出しの次の行に値があれば「要確認」のまま★★"
      "（表は見出しと値が別の行なので、ここを見ないと"
      "値が在るのに「無い」と言ってしまう）",
      ceiling_gap_reason(["天井突入条件", "1200G"]) == NEEDS_LOOK)
    t("★★見出しと値のあいだに1行入っても「要確認」★★"
      "（「まだ載っていない」と読むと2AIが読まずに天井が空欄になる・2026-10-02）",
      ceiling_gap_reason(["天井突入条件", "通常時", "1200G"]) == NEEDS_LOOK)
    t("　同じ行に値があるときも「要確認」",
      ceiling_gap_reason(["天井は1200G+αです。"]) == NEEDS_LOOK)
    t("　語の名簿ではなく数字で見る（「準備中」でも同じ）",
      ceiling_gap_reason(["ゲーム数天井", "準備中"]) == NOT_PUBLISHED)
    t("★★見出しの次の行が更新日でも「読めなかった」と言わない★★"
      "（DMMの機種ページは必ずこの形をしていて、"
      "値が「調査中」の機種まで毎晩2AIへ送られていた）",
      ceiling_gap_reason(["天井・ゾーン・ヤメ時", "最終更新日:2026/09/12",
                          "天井突入条件", "調査中"]) == NOT_PUBLISHED)
    t("　漢字区切りの西暦でも同じ",
      ceiling_gap_reason(["天井・ゾーン・ヤメ時", "2026年11月2日 更新",
                          "天井突入条件", "調査中"]) == NOT_PUBLISHED)
    t("★更新日を外しても、本物の値は残る★",
      ceiling_gap_reason(["天井・ゾーン・ヤメ時", "最終更新日:2026/09/12",
                          "天井突入条件", "1200G"]) == NEEDS_LOOK)
    # --- ★（対照）値を「更新日」と間違えて捨てないこと★（Codexの指摘） ---
    #   ★はじめの書き方（日付らしい数字を場所を問わず消す）だと、
    #     下の4件は全部「まだ載っていません」に倒れていた★＝実際に再現した。
    t("★（対照）4桁＋区切り＋数字を、日付と決めつけない★",
      all(ceiling_gap_reason(["天井期待値", v]) == NEEDS_LOOK
          for v in ("2026.09円", "1500.5枚", "2400-50枚", "9999.99G")))
    t("★（対照）更新日と本物の値が同じ行なら、その行ごと捨てない★",
      ceiling_gap_reason(["天井・ゾーン・ヤメ時",
                          "最終更新日:2026/09/12 天井1200G"]) == NEEDS_LOOK)
    t("　日付に見えて実在しない日は外さない（2026/13/45）",
      ceiling_gap_reason(["天井・ゾーン・ヤメ時", "最終更新日:2026/13/45",
                          "天井突入条件", "調査中"]) == NEEDS_LOOK)

    ng = [n for n, ok in results if not ok]
    print(f"{nl}{len(results) - len(ng)}/{len(results)} 合格")
    if ng:
        print("失敗:", ng)
    return 1 if ng else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--name")
    ap.add_argument("--url", action="append")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not (args.name and args.url):
        ap.print_help()
        return 0
    pages = [read_page(u, args.name) for u in args.url]
    for p in pages:
        print(f"{p['host']:20} {p['reason']:22} 天井 {len(p['ceilings'])} 件")
        for c in p["ceilings"]:
            print(f"     {KINDS[c['kind']]['jp']}: {c['amount']}{c['unit']}"
                  f" / 恩恵={c['benefit']} / 数える対象={c['counted']}")
    r = compare(pages)
    print(chr(10) + json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["adopted"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:
        print(f"★想定外の失敗 {type(e).__name__}: {e}★")
        raise SystemExit(1)
