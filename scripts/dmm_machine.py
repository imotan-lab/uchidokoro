# -*- coding: utf-8 -*-
"""dmm_machine.py — DMMぱちタウンの機種ページから、機種を同定する。

★なぜDMMなのか（2026-08-16・台帳#376）★
  P-WORLDの利用規約がプログラムによるアクセスとデータ収集を禁止しているため、
  同定の正をDMMへ移しました。★通信は blocked_hosts.py が止めます★

★何を取るか★
  https://p-town.dmm.com/machines/<ID>

    型式名     LB/タコスロBD
    メーカー名  ユニバーサルブロス（メーカー公式サイト）
    導入開始日  2026年09月07日（月）予定

  ★表として読む★（正規表現で文を探さない）＝`html_tables` に任せる。

★検定番号は取れません★
  P-WORLDにしか無かったので、同定の芯は
  **DMMの機種ID＋型式名＋機種名＋メーカー＋導入日**になります。
  ★同じ機種IDで結ばれていること（カレンダー→個別ページ）が新しい芯★
  （Codexの助言・依頼211）

★守る線★
  ①URLのIDと、ページが名乗るID（正規URL）が一致すること
  ②型式名・メーカー・導入日のどれかが空なら「同定できない」
  ③同じ項目が2つ以上あって値が違えば止める
  ④パチスロだと確かめられること
  ★迷ったら同定しない★（別機種に情報を流用しないため）

使い方:
    python scripts/dmm_machine.py --id 5049
    python scripts/dmm_machine.py --selftest
"""
from __future__ import annotations

import argparse
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "scripts"))

import automation_policy as _ap      # noqa: E402
import blocked_hosts as _bh          # noqa: E402
import html_tables as _ht            # noqa: E402
import new_machine_watch as _w       # noqa: E402

URL = "https://p-town.dmm.com/machines/%s"
# DMMの見出しの種別の括弧（「 （新台スマスロ）」「 （パチスロ）」など）。ここから後ろは宣伝語
#   ★頭に通称が付く形も同じ括弧★（2026-11-06・「（モンハン新台パチスロ）」）＝通称は「新台」の直前だけ許す
#   （括弧・空白を含まない20字まで。「新台」無しの通称は認めない＝広げすぎない）
_DMM_KIND_SUFFIX = re.compile(
    r"\s*[（(](?:[^（）()\s]{1,20}?新台|新台)?(?:スマスロ|パチスロ|パチンコ|スマパチ)[）)]")
#   ★「新台」の無い通称つき（「（モンハンパチスロ）」）は、上の形が1つも無いときだけ見る★
#   （2026-12-08・DMMが「（モンハン新台パチスロ）」から「新台」を外した日から、サンブレイクの育成がまた止まった）。
#   通称は括弧・空白を含まない1〜20字。種別の語で終わる括弧だけ（宣伝語の名簿は持たない）。
#   ★括弧の直後がDMMの定型句（設定判別…）か見出しの終わりのときだけ★（Codexの指摘＝
#   「獣王（獣王パチスロ）王者の帰還」のように括弧の後ろの続編名を捨てて通さないため）
_DMM_KIND_SUFFIX_NICK = re.compile(
    r"\s*[（(][^（）()\s]{1,20}?(?:スマスロ|パチスロ|パチンコ|スマパチ)[）)](?=\s*(?:設定判別|$))")
_DMM_PACHINKO_KINDS = ("パチンコ", "スマパチ")
_KIND_WORD = re.compile(r"(?:スマスロ|パチスロ|パチンコ|スマパチ)[）)]$")


def _nick_is_own(head: str, m) -> bool:
    """★「新台」の無い通称つきの括弧は、通称がその機種名の略称のときだけ種別の括弧と読む★

    ★なぜ★（Codexの指摘）＝「獣王（王者の帰還パチスロ）」のように続編名が括弧の中にあると、
    括弧ごと切って「獣王」のページとして通してしまう。通称の頭2文字が括弧より前の機種名に在るときだけ認める
    （「モンハン」→「…モンスターハンター…」の「モン」）。
    ★★略称は機種名の文字を順に拾ったものだけ★★（Codexの3回目の指摘＝頭2文字だけだと
    「獣王（獣王王者の帰還パチスロ）」が通った）＝通称のすべての文字が、括弧より前の機種名に
    同じ順で現れるときだけ認める（続編名は機種名に無い字を含むので通らない）。
    """
    inner = m.group(0).strip()
    inner = re.sub(r"^[（(]", "", inner)
    nick = _KIND_WORD.sub("", inner)
    if len(nick) < 2:
        return False
    rest = iter(head[:m.start()])
    return all(ch in rest for ch in nick)
_ID_IN_URL = re.compile(r"/machines/(\d+)")
_DATE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日")
# ★先の機種は日が決まっていない★（2026-08-16・実データ）
#   「2026年11月予定」「2026年11月上旬予定」のように月までのことがある。
#   ★日を勝手に決めない★＝月の精度のまま返し、日はカレンダー側から取る。
_DATE_MONTH = re.compile(r"(\d{4})年(\d{1,2})月")
# ★メーカー欄にはリンクの文言が2つ入る★（実データで確認・2026-08-16）
#   「ユニバーサルブロス(メーカー公式サイト) ユニバーサルブロスの掲載機種一覧」
#   ★2026-08-23に読み方を変えた★＝以前は「（メーカー公式サイト）」で
#   切っていたが、**その案内が無いページがある**（SANKYO）。
#   いまは「社名が先頭と案内の直前の2か所に出る」ことを使って突き合わせる。
_MAKER_CUT = re.compile(r"[（(]\s*メーカー公式サイト\s*[）)]")
#   ★取り切れたか確かめる語★（残っていたら社名ではない＝止める）
_MAKER_LEFTOVER = ("掲載機種一覧", "公式サイト", "一覧")
# ★社名の直後に必ず付く案内★（この直前と先頭の2か所で社名を突き合わせる）
_MAKER_TAIL = "の掲載機種一覧"


class MachineError(Exception):
    """機種ページを同定に使えない（★迷ったら使わない★）。

    ★型のついた情報を持ち回る★（2026-09-10）＝
    直す前は文章だけだったので、問いを作る側が文中の語句を探していた。
    新しい失敗の言い回しは名簿に載るまで問いにならなかった。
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


# ★「未定」の失敗を見分ける印★（呼ぶ側は問題の文でしか受け取れないので、印は1か所に置く）
RELEASE_UNDECIDED_MARK = "導入開始日は未定です"


class ReleaseUndecided(MachineError):
    """★DMMが導入開始日を「未定」と書いている★（2026-10-02）

    「読めない」のではなく「まだ決まっていない」。待つのが正常なので、
    呼ぶ側はこれを見て待ち行列に印（release_tbd）を付け、番兵は知らせない。
    """


class PageDayUndecided(ReleaseUndecided):
    """★機種ページには日付があるが、2AIがその日付を「延期・未定」と記録している★（2026-12-21）

    ★機種ページが「未定」と書いているのとは分ける★（Codex review434 の3＝「未定」の印を付けて機種ページの日付を消すと、
    取れない晩や判断が CONFIRM に変わったときに番兵が判断を照会できなくなる）。page_day＝機種ページに書いてあった日付。
    """
    page_day = ""


def _one(pairs: list, label: str) -> str:
    """その表の中の1項目。★2つ以上あって値が違えば止める★"""
    got = [v for k, v in pairs if str(k).strip() == label]
    vals = {" ".join(str(v).split()) for v in got if str(v).strip()}
    if len(vals) > 1:
        raise MachineError(f"「{label}」が複数あって値が違います: {sorted(vals)}")
    return vals.pop() if vals else ""


def _maker_of(raw: str) -> str:
    """メーカー欄から社名だけを取る。★取り切れなければ止める★

    ★決め打ちで削らない★（2026-08-16）
      欄にはリンクの文言が2つ入る。
      相手が文言を変えたら、黙って変な値を使うより止めるほうが安全
      （そこから先は2AIの出番＝当サイトの鉄則）。

    ★★「切る」のをやめて「説明しきれるか」で決める★★（2026-08-23）
      ★直す前★＝「（メーカー公式サイト）」という**案内の印で切って**いた。
      ところがその案内が**無いページがある**（実測）:

        SANKYO     'SANKYO SANKYOの掲載機種一覧'                     → ★1文字も切れず落ちる★
        オーイズミ  'オーイズミ(メーカー公式サイト) オーイズミの掲載機種一覧' → 通る
        コナミ      'コナミアミューズメント(メーカー公式サイト) …'          → 通る

      9機種で測って1件（Lパチスロ からくりサーカス2＝SANKYO）が
      ★同定できず、その機種は永久に作れない★状態だった。

      ★印を1つ足すのは2段目の場合分け★（うちの鉄則で禁じている形）なので、
      **候補の社名で、残り全部を説明できるか**を見る形にした。

        頭から順に候補を伸ばし、残りが
          ［（メーカー公式サイト）］＋［{候補}の掲載機種一覧］
        だけで**きれいに無くなる**なら、その候補が社名。

      ＝飾りが有っても無くても、片方だけでも同じ規則で読める。
      ★「説明できたか」を見るので、切り取りより厳しい★
      （残りが1文字でも余れば採らない）。

      ★★危うく別のものを壊すところだった★★
      はじめ「社名は先頭と『の掲載機種一覧』の直前の2か所に出る」で書いたが、
      それだと ★一覧リンクが無い形（'平和（メーカー公式サイト）'）が落ちた★。
      既存の試験がそれを捕まえた＝SANKYOを直して平和を壊す寸前だった。
    """
    s = " ".join(str(raw or "").split())
    if not s:
        return ""
    head = ""
    for k in range(1, len(s) + 1):
        cand = s[:k].strip()
        if not cand:
            continue
        rest = s[k:].strip()
        # ★飾りは「その社名で作られたもの」だけ剥がす★
        rest = _MAKER_CUT.sub("", rest, count=1).strip()
        if rest.startswith(cand + _MAKER_TAIL):
            rest = rest[len(cand + _MAKER_TAIL):].strip()
        if not rest:                      # ★全部説明できた＝それが社名★
            head = cand
            break
    if not head:
        raise MachineError(
            f"メーカー欄から社名を取れません: {s[:50]}"
            "／★残りを社名の飾りとして説明できません★")
    if any(w in head for w in _MAKER_LEFTOVER) or len(head) > 40:
        raise MachineError(
            f"メーカー欄の形が変わったようです: {head[:50]}"
            "／★社名として扱いません★（案内文が混ざっています）")
    return head


def _rf0():
    """★型のついた出来事★（読み込みの輪を作らないよう、使うときに取り込む）"""
    import read_failure as _m
    return _m


def _canon_url(want_id: str) -> str:
    return f"https://p-town.dmm.com/machines/{want_id}" if want_id else ""


def _html_observations(html: str) -> dict:
    """★機械が数えたことだけ★を返す（解釈はしない）"""
    import re as _re
    t = str(html or "")
    return {
        "style_open": len(_re.findall(r"<style\b", t, _re.I)),
        "style_close": len(_re.findall(r"</style\s*>", t, _re.I)),
        "script_open": len(_re.findall(r"<script\b", t, _re.I)),
        "script_close": len(_re.findall(r"</script\s*>", t, _re.I)),
        "tables_found": len(_ht.tables(t)),
        "html_length": len(t),
    }


def _facts_from_2ai(html: str, want_id: str) -> dict:
    """★2AIが読んだ基本情報★（無ければ空・確かめられなければ空）"""
    try:
        import page_reading as _pr
        url = _canon_url(want_id)
        if not url:
            return {}
        rec = _pr.find(url, _rf0().STAGE_IDENTITY_FACTS,
                       "メーカー名と導入開始日が同じ表にある")
        if not rec:
            return {}
        ok, _why = _pr.verify(rec, html,
                              stage=_rf0().STAGE_IDENTITY_FACTS,
                              labels=["メーカー名", "導入開始日"])
        return dict(rec.get("fields") or {}) if ok else {}
    except Exception:                                        # noqa: BLE001
        return {}


def parse(html: str, want_id: str = "") -> dict:
    """機種ページを読む。★足りなければ例外★"""
    if not html:
        raise MachineError("ページが空です")
    # ① ページが名乗るID（正規URL）
    # ★canonicalが無ければ止める★（2026-08-16・Codex依頼212の指摘7）
    #   前は「無ければ want_id を使う」形でしたが、それだと
    #   **canonicalを消したページに別のIDを名乗らせて通せて**しまいます
    #   （実測: canonical無し＋ID 9999 で素通りした）。名乗りが無いページは
    #   同定に使いません（★迷ったら同定しない★）。
    m = re.search(r'<link[^>]+rel="canonical"[^>]+href="([^"]+)"', html)
    if not m:
        raise MachineError("ページに正規URL（canonical）がありません"
                           "／★どの機種のページか名乗っていないので使いません★")
    said_url = m.group(1)
    # ★別ホストのcanonicalは受け付けない★（IDだけ合っていても別サイト）
    if not re.match(r"^(https?:)?//p-town\.dmm\.com/", said_url) and \
            not said_url.startswith("/machines/"):
        raise MachineError(f"正規URLがDMMのものではありません: {said_url[:70]}")
    mm = _ID_IN_URL.search(said_url)
    if not mm:
        raise MachineError(f"正規URLから機種IDを読めません: {said_url[:70]}")
    said = mm.group(1)
    if want_id and said != str(want_id):
        raise MachineError(
            f"URLのIDと、ページが名乗るIDが違います（URL {want_id} / ページ {said}）")
    # 表から取る（★1つ目の表が基本情報★）
    # ★型式名は「まだ無い」ことがある★（2026-08-16・実データで確認）
    #   未導入の新台は型式名がまだ載らない（L転生王女＝メーカー・導入日はあるが
    #   型式名なし）。必須にすると**新台を一切扱えなくなる**ので、
    #   基本情報の表かどうかは「メーカー名＋導入開始日」で見分け、
    #   ★型式名はあれば使う／無ければ空で返して、強さの判断は呼び出し側に任せる★
    spec = None
    for tb in _ht.tables(html):
        ks = {str(k).strip() for k, _ in tb["pairs"]}
        if {"メーカー名", "導入開始日"} <= ks:
            spec = tb
            break
    if spec is None:
        # ★★2AIが読んだ値があれば、それを使って続ける★★
        #   （2026-09-10・運営者の基本方針「機械的にやってだめな場合は2AI」）
        #   ★実際に起きたこと★＝出典ページの `<style>` が1つ閉じておらず、
        #   後ろが全部CSSの中身とみなされて、表が1つも読めなかった。
        #   ★確かめること★＝根拠の範囲がいまのページに1か所だけ在り、
        #   その中に両方のラベルと両方の値が入っていること。
        _f = _facts_from_2ai(html, want_id)
        if not _f:
            raise MachineError(
                "基本情報の表（メーカー名・導入開始日）が見つかりません"
                "／★2AIにこのページを読んでもらってください★",
                stage=_rf0().STAGE_IDENTITY_FACTS,
                failed_contract="メーカー名と導入開始日が同じ表にある",
                observations=_html_observations(html),
                url=_canon_url(want_id), raw=html)
        code = str(_f.get("model_code") or "")
        maker = _maker_of(str(_f.get("maker") or ""))
        rel_raw = str(_f.get("release_date") or "")
    else:
        code = _one(spec["pairs"], "型式名")
        maker = _maker_of(_one(spec["pairs"], "メーカー名"))
        rel_raw = _one(spec["pairs"], "導入開始日")
    d = _DATE.search(rel_raw)
    from_cal = False
    page_overruled = ""                   # ★2AIが延期と記録した機種ページの日付（カレンダーの日付で読んだとき）★
    # ② 足りなければ同定できない（★型式名は任意★）
    miss = [n for n, v in (("メーカー", maker),
                           ("導入開始日", rel_raw)) if not v]
    if miss:
        raise MachineError("同定に要る項目がありません: " + "・".join(miss))
    # ★日が決まっていなければ月の精度で返す★（日を勝手に決めない）
    if d:
        rel, prec = ("%s-%02d-%02d" % (d.group(1), int(d.group(2)),
                                       int(d.group(3))), "day")
        # ★★機種ページの日付でも、2AIが「延期・未定」と記録していれば「未定」と同じに扱う★★（2026-12-21・運営者「11時以降に直して」＝
        #   ドラゴンズドグマ2の機種ページが「未定」から延期前の 12/21 に戻り、メーカー公式「2027年3月」と食い違ったまま毎朝🔴が出た）。
        #   ★効くのは同じ (機種の番号, 日付) のときだけ・7日で切れる★（release_verdict.verdict）
        import release_verdict as _rv_d
        if _rv_d.page_day_undecided(said or str(want_id), rel):
            # ★2AIが正しいと決めた、別のカレンダーの日付があればそちらで読む★（Codex review434 の1）
            _cal_d = _CALENDAR_DAYS.get(said or str(want_id), "")
            if _cal_d and _cal_d != rel and _rv_d.calendar_ok(said or str(want_id), _cal_d):
                rel_raw = f"{rel_raw[:40]}（2AIが延期と記録・DMMの導入カレンダーでは{_cal_d}）"
                page_overruled = rel
                rel, from_cal = _cal_d, True
            else:
                _e_d = PageDayUndecided(f"{RELEASE_UNDECIDED_MARK}: 機種ページは {rel} ですが、2AIが延期・未定と記録しています")
                _e_d.heading = _machine_name(html, _w.page_title(html) or "")
                _e_d.page_day = rel
                raise _e_d
    else:
        dm = _DATE_MONTH.search(rel_raw)
        if not dm:
            if "未定" in rel_raw:
                # ★★機種ページが「未定」でも、DMMのカレンダーが日付を出していればその日を使う★★
                #   （2026-11-11・運営者の判断「2A」＝どちらもDMMの情報。読者に記事が無い状態を避ける）。
                #   ★日付は呼ぶ側がこの実行の間だけ渡す（use_calendar_day）★＝2日以内にカレンダーで見た日だけ
                cal = _CALENDAR_DAYS.get(said or str(want_id), "")
                # ★使うときにも2AIの判断を確かめる★（受け取ったあとで判断が変わっても古い日付で読まない・Codex review420）
                if cal:
                    import release_verdict as _rv_p
                    if not _rv_p.calendar_ok(said or str(want_id), cal):
                        cal = ""
                if not cal:
                    _e_u = ReleaseUndecided(f"{RELEASE_UNDECIDED_MARK}: {rel_raw[:40]}")
                    # ★見出しを持たせる★（呼ぶ側が機種名を照合してから「未定」の印を付ける・Codex review425）
                    _e_u.heading = _machine_name(html, _w.page_title(html) or "")
                    raise _e_u
                rel, prec, from_cal = cal, "day", True
                rel_raw = f"{rel_raw[:40]}（DMMの導入カレンダーでは{cal}）"
            else:
                raise MachineError(f"導入開始日を読めません: {rel_raw[:40]}")
        else:
            rel, prec = ("%s-%02d" % (dm.group(1), int(dm.group(2))), "month")
            # ★★機種ページが年月までで、2AIが正しいと決めたカレンダーの日付があれば、その日で読む★★（Codex review444 の1＝
            #   年月だけで読むと、カレンダーの日付を2AIが確かめたあとも古い年月で「新台の範囲外」として外れた）。
            #   呼ぶ側はその年月を機種ページの日付として残す（page_day_overruled・「未定」の印は付けない）
            #   ★別の月の日付は、判断したときの機種ページの年月が今と同じときだけ★（release_verdict.month_verdict・代役 review445）
            #   ★2AIが UNDECIDED と決めたカレンダーの日付なら「未定」と同じ★（年月で記事を作らない・待ち行列から外さない）
            _cal_m = _CALENDAR_SEEN.get(said or str(want_id), "")
            if _cal_m:
                import release_verdict as _rv_m
                _mv = _rv_m.month_verdict(said or str(want_id), _cal_m, rel)
                if _mv == "CONFIRM":
                    rel_raw = f"{rel_raw[:40]}（2AIが確かめたDMMの導入カレンダーでは{_cal_m}）"
                    page_overruled = rel
                    rel, prec, from_cal = _cal_m, "day", True
                # ★別の月の日付への UNDECIDED も「未定」と同じ★（代役 review450＝「カレンダーだけ違う」と読むと、問いの文
                #   「UNDECIDED なら記事に日付を書かない」と食い違い、延期前の古い月で記事を作った）。止まるのは、
                #   カレンダーの日付が新しいあいだ（calendar_fresh・翌月まで）と、判断の7日だけ
                elif _mv == "UNDECIDED":
                    _e_m = PageDayUndecided(f"{RELEASE_UNDECIDED_MARK}: 機種ページは {rel} まで、DMMの導入カレンダーの "
                                            f"{_cal_m} は2AIが延期・未定と記録しています")
                    _e_m.heading = _machine_name(html, _w.page_title(html) or "")
                    _e_m.page_day = rel
                    raise _e_m
    # ④ パチスロか
    title = _w.page_title(html) or ""
    body = html[:4000]
    if "パチスロ" not in title and "パチスロ" not in body:
        raise MachineError("パチスロのページだと確かめられません")
    return {
        "id": said or str(want_id),
        "url": URL % (said or want_id),
        "heading": _machine_name(html, title),
        "model_code": code,
        # ★型式名があるか★＝同定の強さは呼び出し側が決める
        #   （未導入の新台はまだ載らないので、無いこと自体は異常ではない）
        "has_model_code": bool(code),
        "maker": maker,
        "release_date": rel,
        # ★日まで分かっているか★（先の機種は月までのことがある）
        "release_precision": prec,
        "release_raw": rel_raw,
        "planned": "予定" in rel_raw,
        # ★導入日をカレンダーから採ったか★（機種ページは「未定」）
        "release_from_calendar": from_cal,
        # ★機種ページには日付があったが2AIが延期と記録したので、カレンダーの日付で読んだ★（Codex review435 の2＝
        #   呼ぶ側はこの日付を機種ページの日付として残す。「未定」の印は付けない）
        "page_day_overruled": page_overruled,
    }


# ★★機種ページが「未定」のときに使う、カレンダーの日付★★（2026-11-11・運営者の判断「2A」）
#   鍵＝DMMの機種ID／値＝YYYY-MM-DD。呼ぶ側（add_machine_run）が、待ち行列の控えのうち
#   ★2日以内にカレンダーで見た日付だけ★をこの実行の間だけ渡す。ファイルには残さない。
_CALENDAR_DAYS: dict = {}
# ★受け取ったカレンダーの日付（2AIの判断を問わず・形だけ確かめたもの）★＝機種ページが年月までのとき、
#   その日付への判断（CONFIRM・UNDECIDED・判断したときの年月）を parse が照会するため（代役 review445）
_CALENDAR_SEEN: dict = {}


def use_calendar_day(machine_id: str, day: str) -> bool:
    """カレンダーの日付を渡す。形が違えば受け取らない（False）。

    ★★2AIが「その日付で正しい」と決めた日付しか受け取らない★★（2026-12-20・運営者の判断「A」＝カレンダーはその1つだけでは足りない）。
    ドラゴンズドグマ2は機種ページ「未定」・なな徹「2027/3/8」なのに、カレンダーだけ 12/21 のまま残っていた。
    判断の控えは release_verdict.py（CONFIRM のときだけ True・控えが読めなければ受け取らない）。
    ★呼ぶ側（夜の新台・育成）がどこでも、この1か所を通る★
    """
    mid, d = str(machine_id or ""), str(day or "")
    # ★前に受け取った日付は、受け付ける前に消す★（Codex review420＝断ったあとも古い日付で読んでいた）
    _CALENDAR_DAYS.pop(mid, None)
    _CALENDAR_SEEN.pop(mid, None)
    if not re.fullmatch(r"\d{1,7}", mid) or not re.fullmatch(r"20\d\d-\d\d-\d\d", d):
        return False
    _CALENDAR_SEEN[mid] = d
    import release_verdict as _rv
    if not _rv.calendar_ok(mid, d):
        return False
    _CALENDAR_DAYS[mid] = d
    return True


def _machine_name(html: str, title: str) -> str:
    """ページの見出し（★機種名そのものではない★）。

    ★DMMの見出しはSEO用の飾りが付く★（2026-08-16・実データ）
      「L 転生王女と天才令嬢の魔法革命 （新台スマスロ）パチスロ｜設定判別・天井…」
    ここから機種名を切り出そうとすると、切り方の場合分けが増える。
    ★機種名の正はカレンダー側★（そちらは飾りが無い）とし、
    ここは**照合のための見出し**として返すだけにする。
    """
    m = re.search(r'<h1[^>]*>(.*?)</h1>', html, re.S)
    if m:
        t = " ".join(re.sub(r"<[^>]+>", " ", m.group(1)).split())
        if t:
            return t
    return " ".join(str(title).split("|")[0].split())


def name_matches(heading: str, calendar_name: str, my_tags=None) -> tuple:
    """★カレンダーの機種名が、機種ページの見出しと同じ機種を指すか★

    返すもの: (合格?, 理由)

    ★前方一致にしてはいけない★（2026-08-16・Codex依頼212の指摘2／実測で確認）
      見出しには飾りが付くので、前は「カレンダー名の芯が見出しの芯の頭にある」
      で見ていました。しかしこれだと**シリーズ物が素通り**します。

          カレンダー「スマスロ 獣王」 ← 見出し「スマスロ 獣王 王者の帰還 …」 → 通ってしまう
          カレンダー「L北斗の拳」    ← 見出し「L北斗の拳 強敵 …」        → 通ってしまう

      機種IDが一致していても消えません。**カレンダー側が短い名前で
      別シリーズのIDに結んでいたら、同じIDのまま誤同定します**。

    ★新しい場合分けを足さず、既にある完全一致器を使う★（当サイトの鉄則）
      `claim_identity.check_title` は「一致した芯を真に含むより長い候補が
      タイトルにあれば不合格」＝シリーズ違い・続編よけを既に持っています。
      世代・種別（L／スマスロ／パチンコ）は `check_tags` が見ます。
    """
    import claim_identity as _ci
    core = _ci.normalize_core(str(calendar_name or ""))
    head = " ".join(str(heading or "").split())
    if len(core) < 2:
        return False, "カレンダーの機種名が短すぎて同定に使えません"
    if not head:
        return False, "機種ページの見出しがありません"
    # ★★機種名の照合は、DMMの種別の括弧より前だけで見る★★（2026-10-08・更新タスクの自己修正）
    #   DMMの見出しは「機種名 （新台スマスロ）宣伝語」の形で、宣伝語は日によって増える
    #   （「ボーナストリガー」が加わった日から、タコスロの育成が毎朝止まった）。
    #   ★宣伝語の名簿は増やさない★＝DMM自身の形で切る。括弧が無ければ今までどおり全体で見る。
    #   ★切るのは種別の括弧がちょうど1つのときだけ★（Codexの指摘）＝2つ以上あると
    #   どれが境界か決められないので、切らずに今までどおり全体で見る。
    #   （前半が空なら check_title が候補なしで不合格にする＝別の守りは置かない）
    #   ★種別の括弧がパチンコなら、その場で不合格★（Codexの指摘・直す前から check_tags は
    #   同名のパチンコ版の見出しを通していた）。
    kinds = list(_DMM_KIND_SUFFIX.finditer(head))
    if not kinds:
        kinds = [k for k in _DMM_KIND_SUFFIX_NICK.finditer(head) if _nick_is_own(head, k)]
    if any(p in k.group(0) for k in kinds for p in _DMM_PACHINKO_KINDS):
        return False, "機種ページの見出しの種別がパチンコです（パチスロのページではありません）"
    name_part = head
    if len(kinds) == 1:
        name_part = head[:kinds[0].start()].strip()
    ok, why = _ci.check_title(name_part, [core])
    if not ok:
        return False, why
    # 世代・種別（L／スマスロ／パチンコ）の食い違いを見る。
    # ★自機種のタグはカレンダーの機種名から読む★（そちらが飾りの無い正）
    tags = my_tags if my_tags is not None else _ci.detect_tags(calendar_name)
    # ★★種別の括弧はDMMがその機種IDに付けた札で、機種名ではない★★（2026-11-13）
    #   見出し「モグモグ風林火山 大海戦の巻 （スマスロ）パチスロ｜…」の「（スマスロ）」まで機種名として読み、
    #   「題はスマスロ版だが自機種はスマスロではない＝後継機のページの疑い」で、
    #   その機種自身のDMMページ（機種ID・導入日も一致）を材料から外していた（モグモグ風林火山・見える子ちゃん）。
    #   ★括弧で切った機種名（name_part）で世代を見る★＝機種名そのものに「スマスロ」「L」がある
    #   後継機のページは今までどおり止まる。括弧が無い・2つ以上なら name_part は見出し全体のまま（今までどおり）。
    #   （「名前にスマスロ」の印 smart_name は、ここへ来るタグ〈名前から読む・verify_tags〉には入らないので、
    #     「札だけが世代を示す」形のための見直しは置かない）
    ok2, why2 = _ci.check_tags(name_part, tags, [core])
    if not ok2:
        return False, why2
    return True, "見出しと一致"


def fetch(machine_id: str, get=None) -> dict:
    u = URL % machine_id
    _bh.check(u)                           # ★禁止先なら通信しない★
    # ★規約を確かめた先か★（2026-08-16・依頼215の指摘3／台帳#376）
    #   名簿に載っていない・用途違い・確認期限切れなら通さない。
    #   ★JSONを置くだけでは関所にならない★＝実際の通信がここを通る。
    _ok, _why = _ap.allows(u, "machine_identity")
    if not _ok:
        raise MachineError("通信の名簿が通しません: " + _why)
    try:
        with _w.fetching("machine_identity"):
            html = (get or _w._get)(u)
    except Exception as e:                 # noqa: BLE001
        # ★HTTPの状態番号を持ち回る★（2026-11-14）＝待ち行列が「ページが無い（404）」を
        #   文の言い回しではなく番号で見分けるため（DMMが機種IDを振り直した古い控えを外す）
        raise MachineError(f"取得できません（{u}）: {str(e)[:90]}", url=u,
                           observations={"http_status": getattr(e, "status", None)})
    # ★転送された先も確かめる★（2026-08-16・Codex依頼212の指摘7）
    #   要求したIDのURLが別の機種へ転送されていたら、中身は別機種です。
    #   canonicalと二重に見ることで、片方だけ細工されても止まります。
    final = (getattr(_w, "LAST_FINAL_URL", {}) or {}).get("url")
    if final:
        _bh.check(final)                   # 転送先が禁止ホストでも止める
        mf = _ID_IN_URL.search(final)
        if not mf:
            raise MachineError(f"転送先が機種ページではありません: {final[:70]}")
        if mf.group(1) != str(machine_id):
            raise MachineError(
                f"別の機種へ転送されました（要求 {machine_id} / 転送先 "
                f"{mf.group(1)}）")
    return parse(html, str(machine_id))


# ---------------------------------------------------------------- selftest

def _fixture(name: str) -> str:
    p = os.path.join(BASE, "tests", "fixtures", name)
    if not os.path.isfile(p):
        return ""
    import io
    return io.open(p, encoding="utf-8").read()


def _read_failure_tests(t) -> None:
    """★閉じ忘れのページで、2AIの答えを使えるか★（2026-09-10・台帳#609）

    ★実際に踏んだ形★＝出典ページの `<style>` が1つ閉じておらず、
    後ろが全部CSSの中身とみなされて表が1つも読めない。
    ★直す前は例外で終わり★＝その機種は毎朝止まり、問いも出なかった。
    """
    import os as _o
    import tempfile as _tf
    import page_reading as _pr
    import read_failure as _rf

    _keep = _pr.STORE
    _pr.STORE = _o.path.join(_tf.mkdtemp(prefix="uchi_dm609_"),
                             "page_reading.json")
    try:
        _mid = "5054"
        _url = f"https://p-town.dmm.com/machines/{_mid}"
        _spec = ("<table><tr><th>メーカー名</th><td>北電子</td></tr>"
                 "<tr><th>導入開始日</th><td>2026年10月5日</td></tr></table>")
        _html = ("<html><head>"
                 f'<link rel="canonical" href="{_url}">'
                 "<style>a{color:red}</style>"
                 '<style type="text/css">.x{color:blue}'      # ★閉じ忘れ★
                 "</head><body><h1>パチスロ マイジャグラーVI</h1>"
                 + _spec + "</body></html>")
        t("　（前提）閉じ忘れで表が1つも読めない", len(_ht.tables(_html)) == 0)
        _typed = None
        try:
            parse(_html, _mid)
        except MachineError as e:
            _typed = e
        t("★★閉じ忘れで読めないとき、型のついた失敗として投げる★★"
          "（★直す前は文章だけで、2AIへの問いにならなかった★）",
          _typed is not None
          and getattr(_typed, "stage", "") == _rf.STAGE_IDENTITY_FACTS
          and getattr(_typed, "observations", {}).get("style_close") == 1)
        _pr.record("dmm_5054", _url, _rf.STAGE_IDENTITY_FACTS, _pr.READ_FACTS,
                   raw=_html,
                   failed_contract="メーカー名と導入開始日が同じ表にある",
                   agreed_by=["claude", "codex"],
                   why="閉じていない飾りの後ろにある表を生HTMLから読みました",
                   decided_at="2026-09-10", evidence=_spec,
                   evidence_scope=_pr.RAW_RESPONSE,
                   fields={"maker": "北電子",
                           "release_date": "2026年10月5日"})
        # ★例外で落ちるのを「止まった」と数えない★（罠⑤）
        try:
            _got = parse(_html, _mid)
        except MachineError as _e2:
            _got = {"落ちました": type(_e2).__name__}
        t("★★2AIが根拠の範囲つきで答えたら、そのまま進める★★"
          "（★相手が直すまで永久に止まる、をやめる★）",
          _got.get("maker") == "北電子"
          and _got.get("release_date") == "2026-10-05")
        _dup = _html.replace("</body>", _spec + "</body>")
        _blocked = False
        try:
            parse(_dup, _mid)
        except MachineError:
            _blocked = True
        t("　（対照）同じ範囲が2か所あるページでは通さない", _blocked)
    finally:
        _pr.STORE = _keep


def selftest() -> int:
    results = []

    def t(name, cond):
        results.append((name, bool(cond)))
        print(("✅ " if cond else "❌ ") + name)


    _read_failure_tests(t)
    def _catch(fn):
        try:
            fn()
        except Exception as e:            # noqa: BLE001
            return e
        return None

    def raises(fn, word=""):
        try:
            fn()
            return False
        except MachineError as e:
            return (word in str(e)) if word else True

    h = _fixture("dmm_machine_5049.html")
    if not h:
        t("★試験用の保存ページがありません（tests/fixtures）★", False)
    else:
        g = parse(h, "5049")
        t("★★保存したページから同定に要る項目を読める★★（ネットに出ない試験）",
          g["model_code"] == "LB/タコスロBD"
          and g["release_date"] == "2026-09-07")
        t("　メーカー名から飾りを外す（（メーカー公式サイト）を落とす）",
          g["maker"] == "ユニバーサルブロス")
        t("　見出しを取れる（★機種名の正はカレンダー側★）",
          "タコスロ" in g["heading"])
        ok_ = lambda head, cal: name_matches(head, cal)[0]   # noqa: E731
        t("★★カレンダーの名前と機種ページの見出しを照合できる★★",
          ok_(g["heading"], "スマスロ タコスロ")
          and not ok_(g["heading"], "スマスロ北斗の拳"))
        t("　飾りの違い（L／スマスロ／全半角）は吸収する",
          ok_("L 転生王女と天才令嬢の魔法革命 （新台スマスロ）パチスロ｜天井",
              "L転生王女と天才令嬢の魔法革命"))
        # ★★シリーズ違いを通さない★★（2026-08-16・Codex依頼212の指摘2）
        #   前は前方一致だったので「スマスロ 獣王」が
        #   「スマスロ 獣王 王者の帰還」のページに当たっていた（実測）。
        #   機種IDが合っていても、カレンダー側が短い名前で別シリーズの
        #   IDに結んでいたら誤同定するので、名前でも止める。
        t("★★シリーズ違い・続編のページを通さない★★"
          "（獣王 ← 獣王 王者の帰還／北斗の拳 ← 北斗の拳 強敵）",
          not ok_("スマスロ 獣王 王者の帰還 （新台スマスロ）パチスロ｜設定判別",
                  "スマスロ 獣王")
          and not ok_("L北斗の拳 強敵 （新台スマスロ）パチスロ｜天井",
                      "L北斗の拳"))
        t("　（対照）同じ機種なら飾りが付いていても通る",
          ok_("スマスロ ラグナドール （新台スマスロ）パチスロ｜設定判別・天井",
              "スマスロ ラグナドール"))
        # ★★DMMの種別の括弧から後ろは宣伝語★★（2026-10-08・更新タスクの自己修正）
        #   見出しに「ボーナストリガー」が加わった日から、タコスロの育成が
        #   「タイトルで別の機種が名指しされている」で毎朝止まった（実測）。
        #   ★宣伝語の名簿は増やさない★＝DMM自身の形（機種名 （新台◯◯）宣伝語）で切る。
        t("★★DMMの種別の括弧より後ろの宣伝語は、機種名として読まない★★"
          "（タコスロ ← 「（新台パチスロ）ボーナストリガー・設定判別…」）",
          ok_("スマスロ タコスロ （新台パチスロ）ボーナストリガー・設定判別・天井"
              "・ゾーン・解析・打ち方・ヤメ時", "スマスロ タコスロ"))
        # ★★種別の括弧の頭に通称が付く形もDMM自身の形★★（2026-11-06・更新タスクの自己修正）
        #   「（モンハン新台パチスロ）」になった日から、モンハン サンブレイクの育成が
        #   「機種名の後ろに続編・派生の語が続く」で止まった（実測）。
        t("★★種別の括弧の頭に通称が付いても、そこから後ろは宣伝語★★"
          "（モンハン サンブレイク ← 「（モンハン新台パチスロ）設定判別…」）",
          ok_("スマスロ モンスターハンターライズ：サンブレイク （モンハン新台パチスロ）"
              "設定判別・天井・ゾーン・解析・打ち方・ヤメ時",
              "スマスロ モンスターハンターライズ：サンブレイク"))
        # ★★「新台」の無い通称つきの括弧もDMM自身の形★★（2026-12-08・更新タスクの自己修正）
        #   見出しが「（モンハンパチスロ）」になった日から、モンハン サンブレイクの育成が
        #   「機種名の後ろに続編・派生の語が続く」でまた止まった（実測）。
        t("★★種別の括弧の頭に通称が付き「新台」が無くても、そこから後ろは宣伝語★★"
          "（モンハン サンブレイク ← 「(モンハンパチスロ)設定判別…」）",
          ok_("スマスロ モンスターハンターライズ:サンブレイク(モンハンパチスロ)"
              "設定判別・天井・ゾーン・解析・打ち方・ヤメ時",
              "スマスロ モンスターハンターライズ：サンブレイク")
          and ok_("スマスロ モンスターハンターライズ：サンブレイク （モンハンパチスロ）"
                  "設定判別・天井", "スマスロ モンスターハンターライズ：サンブレイク"))
        t("　（対照）「新台」の無い通称つきの括弧の後ろに続編名があれば通さない（Codexの指摘）",
          not ok_("スマスロ 獣王（獣王パチスロ）王者の帰還 設定判別", "スマスロ 獣王")
          and not ok_("スマスロ 獣王 （獣王パチスロ） 王者の帰還 設定判別・天井", "スマスロ 獣王"))
        t("　（対照）続編名が「新台」の無い括弧の中にあれば通さない（Codexの2回目の指摘）",
          not ok_("スマスロ 獣王（王者の帰還パチスロ）設定判別", "スマスロ 獣王")
          and not ok_("スマスロ 獣王（獣王王者の帰還パチスロ）設定判別", "スマスロ 獣王"))
        t("　（対照）「新台」の無い通称つきでも種別がパチンコなら通さない",
          not ok_("スマスロ モンスターハンターライズ：サンブレイク （モンハンパチンコ）"
                  "ボーダー", "スマスロ モンスターハンターライズ：サンブレイク"))
        t("　（対照）「新台」の無い通称つきの括弧の前に続編名があれば通さない",
          not ok_("スマスロ 獣王 王者の帰還 （獣王パチスロ）設定判別",
                  "スマスロ 獣王"))
        t("　（対照）通称つきでも種別がパチンコなら通さない",
          not ok_("スマスロ モンスターハンターライズ：サンブレイク （モンハン新台パチンコ）"
                  "ボーダー", "スマスロ モンスターハンターライズ：サンブレイク"))
        t("　（対照）通称つきの括弧の前に続編名があれば通さない",
          not ok_("スマスロ 獣王 王者の帰還 （獣王新台スマスロ）パチスロ｜設定判別",
                  "スマスロ 獣王"))
        t("★★見出しの種別がパチンコなら、名前が同じでも通さない★★"
          "（直す前から同名のパチンコ版が通っていた・Codexの指摘）",
          not ok_("スマスロ タコスロ （新台パチンコ）パチンコ｜ボーダー",
                  "スマスロ タコスロ"))
        t("★★「（新台スマパチ）」の見出しも、名前が同じでも通さない★★"
          "（DMMはスマパチをこの形で書く・Codexの2回目の指摘）",
          not ok_("スマスロ タコスロ （新台スマパチ）パチンコ｜ボーダー",
                  "スマスロ タコスロ"))
        t("★★種別の括弧が2つ以上あれば切らない★★（どれが境界か決められない・"
          "最初で切ると後ろの続編名を見落とす）",
          not ok_("スマスロ タコスロ（パチスロ）2（新台スマスロ）パチスロ｜解析",
                  "スマスロ タコスロ"))
        t("★★種別の括弧の前に機種名が無ければ通さない★★",
          not ok_("（新台パチスロ）ボーナストリガー・スマスロ タコスロ",
                  "スマスロ タコスロ"))
        # ★★種別の括弧「（スマスロ）」は機種名ではない★★（2026-11-13＝その機種自身のDMMページを
        #   「後継機のページの疑い」で外し、モグモグ風林火山・見える子ちゃんの記事が作れなかった）
        t("★★名前にスマスロが無い機種も、DMMの札が（スマスロ）の自分のページは通す★★",
          ok_("モグモグ風林火山 大海戦の巻 （スマスロ）パチスロ｜設定判別・天井・ゾーン",
              "モグモグ風林火山 大海戦の巻")
          and ok_("パチスロ見える子ちゃん （スマスロ）設定判別・天井・ゾーン・解析",
                  "パチスロ見える子ちゃん"))
        t("　（対照）機種名そのものにスマスロがある後継機のページは、今までどおり通さない",
          not ok_("スマスロ モグモグ風林火山 大海戦の巻 （新台スマスロ）パチスロ｜設定判別",
                  "モグモグ風林火山 大海戦の巻"))
        # ★★取れなかったときは HTTP の状態番号を持ち回る★★（2026-11-14＝待ち行列が「ページが無い」を番号で見分ける）
        def _raise404(u):
            raise _w.WatchError("取得できません（HTTP 404）: " + u, status=404)
        try:
            fetch("5118", get=_raise404)
            _st404 = None
        except MachineError as _e404:
            _st404 = (_e404.observations or {}).get("http_status")
        t("★★取れなかったとき、HTTPの状態番号（404）を例外に残す★★", _st404 == 404)
        t("★★パチンコ版のページを通さない★★",
          not ok_("Pモグモグ風林火山 （新台パチンコ）パチンコ｜ボーダー",
                  "モグモグ風林火山 大海戦の巻"))
        t("　短すぎる名前は同定に使わない", not ok_(g["heading"], "L"))
        t("　導入予定かどうかも分かる", g["planned"] is True)
        _tbd = h.replace("2026年09月07日（月）予定", "未定", 1)
        t("★★導入開始日が「未定」なら、読めない失敗とは別の型で返す★★"
          "（2026-10-02・番兵が毎朝「作れていない」と誤って知らせていた）",
          _tbd != h and (lambda: (
              [isinstance(e, ReleaseUndecided)
               for e in [_catch(lambda: parse(_tbd, "5049"))]][0]))())
        _e_h = _catch(lambda: parse(_tbd, "5049"))
        t("　「未定」の例外は機種ページの見出しを持つ（呼ぶ側が機種名を照合してから印を付ける・Codex review425）",
          isinstance(_e_h, ReleaseUndecided) and name_matches(str(getattr(_e_h, "heading", "") or ""),
                                                              "スマスロ タコスロ")[0])
        # ★★機種ページが「未定」でも、渡されたカレンダーの日付で読む★★（2026-11-11・運営者の判断「2A」）
        _keep_cal = dict(_CALENDAR_DAYS)
        import tempfile as _tf_rv
        import release_verdict as _rv_t
        _keep_rv = _rv_t.STORE
        _td_rv = _tf_rv.mkdtemp(prefix="uchi_rv_")
        try:
            _CALENDAR_DAYS.clear()
            _rv_t.STORE = os.path.join(_td_rv, "release_verdicts.json")
            # ★★2AIの判断が無いカレンダーの日付は受け取らない★★（2026-12-20・運営者の判断「A」）
            _no_verdict = use_calendar_day("5049", "2026-12-07")
            _rv_t.apply({"machine_id": "5049", "day": "2026-12-07", "decision": "UNDECIDED", "by": ["claude", "codex"],
                         "why": "機種ページが未定でなな徹も別の日付・延期とみられる"})
            _undecided = use_calendar_day("5049", "2026-12-07")
            _rv_t.apply({"machine_id": "5049", "day": "2026-12-07", "decision": "CONFIRM", "by": ["claude", "codex"],
                         "why": "カレンダーとなな徹が同じ日付で導入日として正しい"})
            _bad = [use_calendar_day("5049", "2026-9-7"), use_calendar_day("x", "2026-12-07"),
                    use_calendar_day("5049", "2026-12-14")]
            _ok_set = use_calendar_day("5049", "2026-12-07")
            try:
                _gc = parse(_tbd, "5049")
            except MachineError as e:
                _gc = e
            # ★★受け取ったあとで2AIの判断が「未定」に変わったら、残っている日付で読まない★★（Codex review420 の4）
            _rv_t.apply({"machine_id": "5049", "day": "2026-12-07", "decision": "UNDECIDED", "by": ["claude", "codex"],
                         "why": "機種ページが未定でなな徹も別の日付・延期とみられる"})
            _stale = _catch(lambda: parse(_tbd, "5049"))
            _rv_t.apply({"machine_id": "5049", "day": "2026-12-07", "decision": "CONFIRM", "by": ["claude", "codex"],
                         "why": "カレンダーとなな徹が同じ日付で導入日として正しい"})
            use_calendar_day("5049", "2026-12-07")
            _refused = use_calendar_day("5049", "2026-12-14")
            _stale2 = _catch(lambda: parse(_tbd, "5049"))
            use_calendar_day("5049", "2026-12-07")
            _empty_call = use_calendar_day("5049", "")
            _stale3 = _catch(lambda: parse(_tbd, "5049"))
            use_calendar_day("5049", "2026-12-07")
            _other = _catch(lambda: parse(_tbd.replace("/machines/5049", "/machines/5050"), "5050"))
            _dated = parse(h, "5049")
            # ★★機種ページの日付に2AIが「延期・未定」と記録していれば「未定」と同じに扱う★★（2026-12-21）
            _rv_t.apply({"machine_id": "5049", "day": "2026-09-07", "decision": "UNDECIDED", "by": ["claude", "codex"],
                         "why": "機種ページの日付は延期前のままでメーカー公式は別の月"})
            _CALENDAR_DAYS.clear()            # ★前の段で受け取ったカレンダーの日付を残さない★（残っていればそちらで読むのが正しい）
            _pg_und = _catch(lambda: parse(h, "5049"))
            _pg_other = parse(h.replace("/machines/5049", "/machines/5050"), "5050")
            # ★2AIが正しいと決めた別のカレンダーの日付があれば、そちらで読む★（Codex review434 の1）
            _rv_t.apply({"machine_id": "5049", "day": "2027-03-08", "decision": "CONFIRM", "by": ["claude", "codex"],
                         "why": "カレンダーの新しい日付がメーカー公式と同じで今の導入日"})
            use_calendar_day("5049", "2027-03-08")
            try:
                _pg_cal = parse(h, "5049")
            except MachineError as _e_pc:
                _pg_cal = _e_pc
            _CALENDAR_DAYS.clear()
            _rv_t.apply({"machine_id": "5049", "day": "2026-09-07", "decision": "CONFIRM", "by": ["claude", "codex"],
                         "why": "機種ページの日付がメーカー公式と同じで今の導入日"})
            _pg_conf = parse(h, "5049")
            # ★★機種ページが年月まで＋2AIが確かめたカレンダーの日付★★（Codex review444 の1）
            _h_mo = h.replace("2026年09月07日（月）予定", "2026年10月予定", 1)
            _rv_t.apply({"machine_id": "5049", "day": "2026-12-23", "decision": "CONFIRM", "by": ["claude", "codex"],
                         "why": "カレンダーの日付がメーカー公式と同じで今の導入日"})
            use_calendar_day("5049", "2026-12-23")
            _h_mo12 = h.replace("2026年09月07日（月）予定", "2026年12月予定", 1)
            _pg_mo = _catch(lambda: parse(_h_mo12, "5049")) or parse(_h_mo12, "5049")
            _pg_mo_x = _catch(lambda: parse(_h_mo, "5049")) or parse(_h_mo, "5049")
            _CALENDAR_DAYS.clear()
            _CALENDAR_SEEN.clear()
            _pg_mo0 = _catch(lambda: parse(_h_mo, "5049")) or parse(_h_mo, "5049")
            # ★別の月の CONFIRM は、判断したときの年月が今と同じときだけ★（代役 review445）
            _rv_t.apply({"machine_id": "5049", "day": "2027-01-05", "decision": "CONFIRM", "by": ["claude", "codex"],
                         "why": "カレンダーの日付がメーカー公式と同じで今の導入日", "page_month": "2026-10"})
            use_calendar_day("5049", "2027-01-05")
            _pg_mo_pm = _catch(lambda: parse(_h_mo, "5049")) or parse(_h_mo, "5049")
            _h_mo3 = h.replace("2026年09月07日（月）予定", "2027年03月予定", 1)
            _pg_mo_ch = _catch(lambda: parse(_h_mo3, "5049")) or parse(_h_mo3, "5049")
            # ★カレンダーの日付を2AIが UNDECIDED と決めたら「未定」と同じ★
            _rv_t.apply({"machine_id": "5049", "day": "2026-12-28", "decision": "UNDECIDED", "by": ["claude", "codex"],
                         "why": "延期のお知らせがありカレンダーの日付はまだ決まっていない"})
            use_calendar_day("5049", "2026-12-28")
            _pg_mo_u = _catch(lambda: parse(_h_mo12, "5049"))
            _pg_mo_u2 = _catch(lambda: parse(_h_mo, "5049"))
        finally:
            _CALENDAR_DAYS.clear()
            _CALENDAR_DAYS.update(_keep_cal)
            _CALENDAR_SEEN.clear()
            _rv_t.STORE = _keep_rv
            import shutil as _sh_rv
            _sh_rv.rmtree(_td_rv, ignore_errors=True)
        t("★★2AIの判断が無い・「未定」と決めたカレンダーの日付は受け取らない★★（2026-12-20・運営者の判断「A」＝"
          "ドラゴンズドグマ2のカレンダーだけが古い日付を残していた）",
          _no_verdict is False and _undecided is False)
        t("★★受け取ったあとで判断が変わった・別の日付を断ったときは、前に受け取った日付で読まない★★（Codex review420 の4）",
          isinstance(_stale, ReleaseUndecided) and _refused is False and isinstance(_stale2, ReleaseUndecided))
        t("　空の候補で呼んでも、前に受け取った日付を消す（Codex review421 の3）",
          _empty_call is False and isinstance(_stale3, ReleaseUndecided))
        t("★★2AIが正しいと決めた日付だけ受け取る（別の日付は受け取らない）★★、機種ページが「未定」ならその日付（日まで）で読み、カレンダー由来と印を付ける",
          _ok_set and _bad == [False, False, False] and isinstance(_gc, dict) and _gc["release_date"] == "2026-12-07"
          and _gc["release_precision"] == "day" and _gc["release_from_calendar"] is True)
        t("　（対照）別の機種IDには使わない・機種ページに日付があればそちらを使う",
          isinstance(_other, ReleaseUndecided) and _dated["release_date"] == "2026-09-07"
          and _dated["release_from_calendar"] is False)
        t("★★機種ページの日付でも、2AIが延期・未定と記録していれば「未定」と同じ型で返す（見出しつき）★★（2026-12-21・ドラゴンズドグマ2）",
          isinstance(_pg_und, PageDayUndecided) and RELEASE_UNDECIDED_MARK in str(_pg_und)
          and _pg_und.page_day == "2026-09-07"
          and name_matches(str(getattr(_pg_und, "heading", "") or ""), "スマスロ タコスロ")[0])
        t("★★機種ページの日付が延期と記録され、2AIが正しいと決めた別のカレンダーの日付があれば、そちらで読む★★（Codex review434 の1）",
          isinstance(_pg_cal, dict) and _pg_cal["release_date"] == "2027-03-08" and _pg_cal["release_from_calendar"] is True
          and _pg_cal["page_day_overruled"] == "2026-09-07")
        t("★★機種ページが年月までで、2AIが確かめた同じ月のカレンダーの日付があればその日で読み、年月を名乗る（判断したときの年月が無い別の月の日付は使わない）★★（Codex review444 の1・代役 review445）",
          isinstance(_pg_mo, dict) and _pg_mo["release_date"] == "2026-12-23" and _pg_mo["release_from_calendar"] is True
          and _pg_mo["page_day_overruled"] == "2026-12"
          and isinstance(_pg_mo_x, dict) and _pg_mo_x["release_date"] == "2026-10"
          and isinstance(_pg_mo0, dict) and _pg_mo0["release_date"] == "2026-10" and _pg_mo0["page_day_overruled"] == "")
        t("★★年月までの機種ページ：別の月の CONFIRM は判断したときの年月が今と同じときだけ使い、変わったら年月で読む★★（代役 review445）",
          isinstance(_pg_mo_pm, dict) and _pg_mo_pm["release_date"] == "2027-01-05"
          and isinstance(_pg_mo_ch, dict) and _pg_mo_ch["release_date"] == "2027-03" and _pg_mo_ch["page_day_overruled"] == "")
        t("★★年月までの機種ページ：カレンダーの日付を2AIが UNDECIDED と決めたら（別の月でも）「未定」と同じ型で返す（年月つき）★★（代役 review445・450）",
          isinstance(_pg_mo_u, PageDayUndecided) and _pg_mo_u.page_day == "2026-12"
          and isinstance(_pg_mo_u2, PageDayUndecided) and _pg_mo_u2.page_day == "2026-10")
        t("　（対照）機種ページの日付のまま読んだときは、延期と記録した日付を名乗らない",
          _dated["page_day_overruled"] == "" and isinstance(_pg_conf, dict) and _pg_conf["page_day_overruled"] == "")
        t("　（対照）別の機種・CONFIRM なら機種ページの日付のまま読む",
          isinstance(_pg_other, dict) and _pg_other["release_date"] == "2026-09-07"
          and isinstance(_pg_conf, dict) and _pg_conf["release_date"] == "2026-09-07")
        t("　（対照）読めない日付は今までどおりの失敗で、未定とは分ける",
          (lambda e: isinstance(e, MachineError)
           and not isinstance(e, ReleaseUndecided))(
              _catch(lambda: parse(h.replace("2026年09月07日（月）予定",
                                              "近日", 1), "5049"))))
        t("★★URLのIDとページが名乗るIDが違えば止める★★",
          raises(lambda: parse(h, "9999"), "違います"))
        # ★★名乗りが無いページを通さない★★（2026-08-16・Codex依頼212の指摘7）
        #   前は canonical が無ければ要求したIDを信じていたので、
        #   canonicalを消したページに別IDを名乗らせて通せた（実測）。
        _noc = re.sub(r'<link[^>]+rel="canonical"[^>]*>', "", h)
        t("★★正規URL（canonical）が無ければ止める★★"
          "（消せば別IDで通せてしまうため）",
          raises(lambda: parse(_noc, "9999"), "canonical"))
        _other = re.sub(r'(<link[^>]+rel="canonical"[^>]+href=")[^"]+',
                        r"\1https://example.com/machines/5049", h)
        t("★★別のサイトの正規URLは受け付けない★★（IDだけ合っていても別物）",
          raises(lambda: parse(_other, "5049"), "DMM"))
        # ★★型式名は「まだ無い」ことがある（2026-08-16）★★
        #   未導入の新台は型式名が載らない。必須にすると新台を扱えない。
        _nocode = parse(h.replace("型式名", "型式めい"), "5049")
        t("★★型式名がまだ無くても同定できる★★"
          "（未導入の新台は載らない・必須にすると新台を扱えない）",
          _nocode["has_model_code"] is False and _nocode["model_code"] == ""
          and _nocode["maker"] == "ユニバーサルブロス")
        t("　（対照）型式名があるときは必ず使う", g["has_model_code"] is True)
        t("★★メーカーが無ければ同定しない★★",
          raises(lambda: parse(h.replace("メーカー名", "めーかー名"), "5049"),
                 "見つかりません"))
        t("　空なら止める", raises(lambda: parse("", "5049")))

    h2 = _fixture("dmm_machine_4709.html")
    if h2:
        g2 = parse(h2, "4709")
        t("　別の機種でも読める（七つの魔剣が支配する）",
          g2["model_code"] == "L七つの魔剣が支配するPU"
          and g2["maker"].startswith("コナミ")
          and g2["release_date"] == "2025-01-20")
        t("　すでに導入済みなら「予定」ではない", g2["planned"] is False)

    # ★メーカー欄の形が変わったら止める★（黙って変な値を使わない）
    t("★★メーカー欄に案内文が残っていたら社名にしない★★"
      "／相手が文言を変えたら止めて2AIへ回す",
      raises(lambda: _maker_of("ユニバーサルブロスの掲載機種一覧"), "形が変わった")
      and raises(lambda: _maker_of("")) is False)
    t("　（対照）いまの形なら社名だけを取れる",
      _maker_of("ユニバーサルブロス(メーカー公式サイト) "
                "ユニバーサルブロスの掲載機種一覧") == "ユニバーサルブロス"
      and _maker_of("平和（メーカー公式サイト）") == "平和")
    # ★★公式サイトの案内が無いページ★★（2026-08-23・実測で見つけた）
    #   ★これが無いと、その社の機種は永久に作れない★
    #   実データ: Lパチスロ からくりサーカス2（DMM 5019・SANKYO）
    #   9機種を測って1件がこの形だった。
    def _maker_is(raw, want):
        """★例外で落ちても ❌ として数える★（後ろの試験を止めないため）"""
        try:
            return _maker_of(raw) == want
        except Exception:                                    # noqa: BLE001
            return False

    t("★★公式サイトの案内が無くても社名を取れる（SANKYO）★★"
      "／これが落ちると、その社の新台は永久に作れない",
      _maker_is("SANKYO SANKYOの掲載機種一覧", "SANKYO"))
    t("　社名に空白が入っていても読める",
      _maker_is("AB CD(メーカー公式サイト) AB CDの掲載機種一覧", "AB CD"))
    t("　案内が何も付かない形も読める",
      _maker_is("ユニバーサルブロス", "ユニバーサルブロス"))
    t("★★別の社の一覧が混ざっていたら採らない★★"
      "／候補で残りを説明しきれない形は止める",
      raises(lambda: _maker_of("SANKYO 平和の掲載機種一覧"), "形が変わった")
      or raises(lambda: _maker_of("SANKYO 平和の掲載機種一覧"), "説明できません"))
    t("★★規約で禁止された先には通信しない★★（P-WORLDの機種ページ）",
      _bh.is_blocked("https://www.p-world.co.jp/machine/database/10510"))
    t("　DMMは通ってよい",
      not _bh.is_blocked("https://p-town.dmm.com/machines/5049"))

    ng = sum(1 for _, o in results if not o)
    print()
    print("%d/%d 合格" % (len(results) - ng, len(results)))
    return 1 if ng else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="DMMの機種ページから同定する")
    ap.add_argument("--id")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.selftest:
        return selftest()
    if not a.id:
        ap.print_help()
        return 0
    try:
        g = fetch(a.id)
    except MachineError as e:
        print("★" + str(e) + "★")
        return 1
    for k in ("id", "heading", "model_code", "has_model_code", "maker",
              "release_date", "planned", "url"):
        print("  %-13s %s" % (k, g[k]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
