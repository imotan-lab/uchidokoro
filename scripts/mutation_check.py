# -*- coding: utf-8 -*-
"""mutation_check.py — ★守りをわざと壊して、試験が赤くなるか確かめる★

★なぜ要るか（2026-08-23・Codexの再レビュー指摘5）★
  2026-08-23の一日で、私は★「自分で作った材料で採点する試験」を4回★書いた。
  どれも「試験が通った」を根拠に完成と報告しかけ、
  ★毎回Codexか対照実験が止めた★。

  実例:
    ・text_kept の試験が LEAD_TEMPLATE と比べていた（テンプレを変えると両辺が動く）
    ・待ち行列の形を手で真似ていた（本物の鍵が変わっても気づかない）
    ・page_decision の試験材料が必ず basis を持っていた（黒名簿の危険が出ない）
    ・通し試験の材料も手作りで、抽出器の保存漏れを検出できない

  ★人の注意では止まらない★ので、機械が毎回試す。

★やること★
  守りの1行を壊した写しを作り、**その試験が赤くなること**を求める。
  赤くならなければ「その守りは試験で守られていない」＝★NG★。

★★作業ツリーは触らない★★
  一時ディレクトリへ写してから壊す。元のファイルは読むだけ。

使い方:
    python scripts/mutation_check.py            # 全部試す
    python scripts/mutation_check.py --list     # 何を壊すかだけ見る
    python scripts/mutation_check.py --fast --files scripts/x.py --jobs 4   # 4組に分けて同時に
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

# ★自分の出力も utf-8 で★（親が cp932 だと理由を出す所で落ちる）
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:                                            # noqa: BLE001
    pass

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ★壊し方の一覧★（Codexが挙げた6つ＋自分で踏んだ分）
#   file … 壊すファイル / before → after / run … 赤くなるべき試験
# ★★外した壊し方（理由を残す）★★
#   2026-08-26、運営者の指示で**記事にサイト名を出さない**ことにした
#   （「ほかサイトのコピーと思われたくない」）。
#   これにより `strip_allowed_basis`（サイト名入りの名乗りを監査17の
#   対象から外す仕組み）は、外すものが無くなった＝**壊しても何も起きない**。
#   ・「根拠の名乗りも他サイト名として弾く」（Codex16回目）
#   ・「recheck が監査17と別の見方をする」（Codex17回目）
#   ★仕組み自体は残している★＝将来また名乗りを付けるときに要る。
#   ★同じ壊し方を戻さないこと★＝いまの取り決めでは必ず「捕まえられない」
#   と出て、本物の見落としが埋もれる。
# ★置き場を決める道具の名前は、字面で書かない★（2026-09-13）＝
#   監査38は「この道具を取り込まずに名前だけ使っている」を見張るので、
#   ★壊す目印として文字を持っているだけのここが引っかかる★。
#   組み立てれば値は同じで、監査の見ている形には当たらない。
_PATHS_PY = "scripts/local" + "_paths.py"

# ★★自動で採用する条件（2行）★★（2026-09-17）
#   ★壊し方の目印は、本番の2行をそのまま持つ★＝
#   ここを書き換えたら、壊し方の目印も必ず合わなくなる（表の検査が知らせる）。
_AUTO_ACCEPT_LINES = (
    '        if r.get("identity_ok") and not (r.get("reason_codes") or []) ' + chr(92)
    + chr(10)
    + '                and _mc_state in (None, "", "MATCH"):' + chr(10)
    + "            accepted.add(_url)")

MUTATIONS = [
    {
        "why": "★見張り54がポチポチくんの画面に出る注記を読まない"
               "（★「外部の実戦値」などが setting.html の注記に入っても気づかない＝2026-10-14★）★",
        "file": "scripts/audit_site.py",
        "before": '        for h in _judge_54_wording(" ".join(_notes)):',
        "after": "        for h in []:",
        "run": ["scripts/audit_site.py"],
        "issues": [],
    },
    {
        "why": "★見張り54が「実戦値」などの語を見ない"
               "（★外の解析・データを参照したと読める言い回しが記事に戻る＝2026-10-14★）★",
        "file": "scripts/audit_site.py",
        "before": '    "実戦報告", "実戦データ", "実戦値", "解析情報", "公式解析", "各解析",',
        "after": '    "実戦報告", "実戦データ", "解析情報", "公式解析", "各解析",',
        "run": ["scripts/audit_site.py"],
        "issues": [],
    },
    {
        "why": "★見張り54が「確認が◯件」の形を見ない"
               "（★「確認1件のみ」「確認が1件のみのため未確定」が素通りして読者に出る＝2026-10-14★）★",
        "file": "scripts/audit_site.py",
        "before": '    r"確認\\s*(?:が|は)?\\s*[0-9０-９一二三四五六七八九十百]+\\s*件",',
        "after": '    r"(?!)",',
        "run": ["scripts/audit_site.py"],
        "issues": [],
    },
    {
        "why": "★運営者へ回したとき、読めていない日数だけ戻して回数（n）を残す"
               "（★部分的な退行＝見える子ちゃんの n=5 がそのまま残る・Codex review231★）★",
        "file": "scripts/grow_machine.py",
        "before": "        book[slug] = dict(rec, n=0, u=0)",
        "after": "        book[slug] = dict(rec, u=0)",
        "run": ["scripts/grow_machine.py"],
        "issues": [],
    },
    {
        "why": "★運営者へ回したあとも、回数を0に戻さない"
               "（★答えのあとも詰まるたびに1日目からすぐ運営者へ届く＝見える子ちゃん n=5・10/14★）★",
        "file": "scripts/grow_machine.py",
        "before": "    _stuck_reset(slug)\n",
        "after": "    pass\n",
        "run": ["scripts/grow_machine.py"],
        "issues": [],
    },
    # ★★線を変えたら記事の狙い目も未確認に戻す（2026-10-13・Codex review228）★★
    {
        "why": "★片側だけに指紋がある食い違いを、関所が見逃す"
               "（★記事にだけ前の線から作った狙い目の文が残って読者に出る＝review228 のP1★）★",
        "file": "scripts/target_projection.py",
        "before": "    if bool(mid) != bool(did):",
        "after": "    if False:",
        "run": ["scripts/target_projection.py"],
        "issues": [],
    },
    {
        "why": "★記事を未確認に戻すとき、狙い目の文を残す"
               "（★指紋だけ外れて古い値の文が読者に出続ける★）★",
        "file": "scripts/target_projection.py",
        "before": '            s["body"] = [PENDING_TEXT]',
        "after": "            pass",
        "run": ["scripts/target_projection.py"],
        "issues": [],
    },
    {
        "why": "★線を書いた道具が、記事の狙い目を未確認に戻さない"
               "（★チェッカー等は隠れても記事にだけ古い値が出る＝review228 のP1★）★",
        "file": "scripts/checker_verdict.py",
        "before": ('    if "publication_policy" in new and not new.get("targetProjection") \\\n'
                   "            and _unsync_article(slug) != 0:"),
        "after": "    if False:",
        "run": ["scripts/checker_verdict.py"],
        "issues": [],
    },
    {
        "why": "★記事を読んだあとに別の書き手が変えても、古い写しで上書きする"
               "（★その間に入った確認済みの情報が消える＝review229 のP1★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if _dg() != d0:",
        "after": "        if False:",
        "run": ["scripts/checker_verdict.py"],
        "issues": [],
    },
    {
        "why": "★同じ線を書き直しただけで、そろった状態を解く"
               "（★記事がわけもなく隠れ、無駄な書き込みが起きる＝review228 のP2★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if not (_tpv.renderable(out)",
        "after": "        if True or not (_tpv.renderable(out)",
        "run": ["scripts/checker_verdict.py"],
        "issues": [],
    },
    {
        "why": "★2AIが決めた0Gの線（リセット直後から狙える）を、線を書く道具が断る"
               "（★2026-11-08 まどマギ フォルテが 100G のまま直せなかった★）★",
        "file": "scripts/checker_verdict.py",
        "before": ("            v = _int(md.get(lv))\n"
                   "            # ★線は0Gも受け取る★（リセット直後から狙える機種がある・2026-11-08）。天井は1以上のまま\n"
                   "            if v is None or not (0 <= v <= MAX_VALUE):"),
        "after": ("            v = _int(md.get(lv))\n"
                  "            if v is None or not (0 < v <= MAX_VALUE):"),
        "run": ["scripts/checker_verdict.py"],
        "issues": [],
    },
    {
        "why": "★交換率ごとの線で、2AIが決めた0Gを断る（直下の線と同じ穴が交換率の側に残る）★",
        "file": "scripts/checker_verdict.py",
        "before": ("            v = _int(rv.get(lv))\n"
                   "            if v is None or not (0 <= v <= MAX_VALUE):"),
        "after": ("            v = _int(rv.get(lv))\n"
                  "            if v is None or not (0 < v <= MAX_VALUE):"),
        "run": ["scripts/checker_verdict.py"],
        "issues": [],
    },
    # ★★名簿に無いメーカーで新台を止めない（2026-10-10・L牙狼が12晩止まった）★★
    {
        "why": "★名簿に無いメーカーの新台を、見つけた段で待たせる"
               "（★人が名簿へ足すまで止まる＝L牙狼 闇を照らす者が12晩★）★",
        "file": "scripts/dmm_discover.py",
        "before": '    mid = index.get(_norm(got["maker"])) or dmm_maker_key(got["maker"])',
        "after": '    mid = index.get(_norm(got["maker"]))',
        "run": ["scripts/dmm_discover.py"],
        "issues": [],
    },
    {
        "why": "★DMMの表示名の呼び名（dmm:…）を名簿の登録として返さない"
               "（★公開の関所が「名簿にありません」で止める★）★",
        "file": "scripts/dmm_discover.py",
        "before": "    if is_dmm_maker_key(maker_id):",
        "after": "    if False:",
        "run": ["scripts/dmm_discover.py"],
        "issues": [],
    },
    {
        "why": "★待ち行列のメーカーが空の新台を、名簿に無い社のとき結ばない"
               "（★既に控えに入っている機種が毎晩『名前かメーカーが取れない』で飛ばされる★）★",
        "file": "scripts/add_machine_run.py",
        "before": '                    or _dd2.dmm_maker_key(got["maker"]))',
        "after": '                    or "")',
        "run": ["scripts/add_machine_run.py"],
        "issues": [],
    },
    {
        "why": "★名簿に無い社のメーカー欄を、表示名どおりでも一致にしない"
               "（★全部の名鑑ページが2AIへの問いになり、夜の枠を食う★）★",
        "file": "scripts/model_code_lookup.py",
        "before": "        if _ec and _ec in _cores:",
        "after": "        if False:",
        "run": ["scripts/model_code_lookup.py"],
        "issues": [],
    },
    {
        "why": "★名簿に無い社どうしを、名前の一部が重なるだけで一致にする"
               "（★別会社の名鑑ページが2AIを通らずに材料へ入る＝Codex review223のP1★）★",
        "file": "scripts/model_code_lookup.py",
        "before": "        if _ec and _ec in _cores:",
        "after": "        if _ec and any(_ec in c for c in _cores):",
        "run": ["scripts/model_code_lookup.py"],
        "issues": [],
    },
    # ★★読めていない出典がある日は、運営者への3回に数えない（2026-10-12・見える子ちゃん）★★
    {
        "why": "★読めていない出典がある日も、運営者へ回す3回に数える"
               "（★2AIの控えが一時的に切れただけで、古い質問が運営者へ届く★）★",
        "file": "scripts/grow_machine.py",
        "before": "    if not count:",
        "after": "    if False:",
        "run": ["scripts/grow_machine.py"],
        "issues": [],
    },
    {
        "why": "★読めていない日がいくら続いても、運営者へ回さない"
               "（★ずっと読めない出典が1つある機種が、永久に届かない＝Codex review226 のP2★）★",
        "file": "scripts/grow_machine.py",
        "before": "        if u >= STUCK_UNREAD_LIMIT:",
        "after": "        if False:",
        "run": ["scripts/grow_machine.py"],
        "issues": [],
    },
    {
        "why": "★運営者へ回す関数が、読めていない日の数を見ない"
               "（★7日続いても、回数の控えが3に届かないので黙って届かない★）★",
        "file": "scripts/grow_machine.py",
        "before": "    if _n < STUCK_ASK_LIMIT and _u < STUCK_UNREAD_LIMIT:",
        "after": "    if _n < STUCK_ASK_LIMIT:",
        "run": ["scripts/grow_machine.py"],
        "issues": [],
    },
    {
        "why": "★内容が消える日の数え方に、出典を全部読めたかを渡さない"
               "（★数えない道が作られても、本番から一度も使われない★）★",
        "file": "scripts/grow_machine.py",
        "before": '                               count=bool(got.get("all_urls_complete")))',
        "after": "                               count=True)",
        "run": ["scripts/grow_machine.py"],
        "issues": [],
    },
    {
        "why": "★DMMの欄（リンクの案内つき）を、DMMの読み方で社名にせずに比べる"
               "（★名簿に無い社の新台で、DMMの機種ページそのものが材料から外れる"
               "＝L牙狼 10/10の夜★）★",
        "file": "scripts/model_code_lookup.py",
        "before": "            _cores.add(_ci.normalize_core(_dmm_mk._maker_of(mk)))",
        "after": "            pass",
        "run": ["scripts/model_code_lookup.py"],
        "issues": [],
    },
    {
        "why": "★見えない字・制御文字を含む名前で DMM の呼び名を作る"
               "（★公開の関所が名簿の社と同じに扱う＝Codex review223のP2★）★",
        "file": "scripts/dmm_discover.py",
        "before": "    if not d or not d.isprintable():",
        "after": "    if not d:",
        "run": ["scripts/dmm_discover.py"],
        "issues": [],
    },
    {
        "why": "★名簿に無い社の呼び名（dmm:…）そのものを銘柄の芯にする"
               "（★題の尾部の照合に内部の呼び名が混ざる★）★",
        "file": "scripts/model_code_lookup.py",
        "before": '    if not conf.get("from_dmm"):',
        "after": "    if True:",
        "run": ["scripts/model_code_lookup.py"],
        "issues": [],
    },
    {
        "why": "★型式接頭辞「LB」をスマスロの印と見なさない"
               "（★info が空の新台経路の LB 機が、DMMの題に『スマスロ』が付いた日から"
               "本人性の確認で毎朝止まる＝dmm_5089 の実例★）★",
        "file": "scripts/claim_identity.py",
        "before": '_L_PREFIX_RE = re.compile(r"(?:^|[\\s　【\\[(（])[lｌ][bｂ]?(?=[^a-z]|$)", re.IGNORECASE)',
        "after": '_L_PREFIX_RE = re.compile(r"(?:^|[\\s　【\\[(（])[lｌ](?=[^a-z]|$)", re.IGNORECASE)',
        "run": ["scripts/claim_identity.py"],
        "issues": [],
    },
    {
        "why": "★DMMで確かめた型式名（L…）をスマスロの手がかりにしない"
               "（★名前にスマスロ・Lが無い新台経路の機種が、DMMの題に『スマスロ』が付いた日から"
               "本人性の確認で毎朝止まる＝pw_10523・pw_10501 の実例★）★",
        "file": "scripts/claim_identity.py",
        "before": "    elif _L_MODEL_CODE_RE.match(unicodedata.normalize(",
        "after": "    elif False and _L_MODEL_CODE_RE.match(unicodedata.normalize(",
        "run": ["scripts/claim_identity.py"],
        "issues": [],
    },
    {
        "why": "★DMMの見出しの照合に自機種のタグを渡さない"
               "（★型式名からスマスロと分かっても名前だけで判定され、pw_10523・pw_10501 の"
               "本人性の確かめ直しが毎朝止まる★＝Codexの指摘P1）★",
        "file": "scripts/add_machine_run.py",
        "before": '    ok, why = _dm.name_matches(got["heading"], name, my_tags=my_tags)',
        "after": '    ok, why = _dm.name_matches(got["heading"], name)',
        "run": ["scripts/add_machine_run.py"],
        "issues": [],
    },
    {
        "why": "★育成の本人性の確かめ直しに自機種のタグを渡さない"
               "（★名前にスマスロ表記の無いL機の育成が毎朝止まる＝pw_10523★＝Codexの指摘P1）★",
        "file": "scripts/grow_machine.py",
        "before": "    verify = _ft_v.partial(verify, my_tags=_ci_v.verify_tags(cur, name))",
        "after": "    pass",
        "run": ["scripts/grow_machine.py"],
        "issues": [],
    },
    {
        "why": "★AIごとの判断がそろっているかを見ない"
               "（★1つだけの実行が「2AIで決めた」ことになる＝"
               "実行漏れ・配線切れに気づけない★＝Codexの指摘1）★",
        "file": "scripts/maker_identity_cache.py",
        "before": "    if not _cv.judges_exact(list(_dec)):",
        "after": "    if False:",
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [694, 696],
    },
    {
        "why": "★AIごとの結論が、控えの結論と同じかを見ない"
               "（★割れている判断を「2AIで一致した」ことにできる★）★",
        "file": "scripts/maker_identity_cache.py",
        "before": '        if _d["verdict"] != rec["verdict"]:',
        "after": "        if False:",
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [696],
    },
    {
        "why": "★AIが読んだ本文が、控えた本文と同じかを見ない"
               "（★別のページを読んだ判断でも「一致」になる／"
               "2AIが読んだあとに相手が書き換えても許可が付く★）★",
        "file": "scripts/maker_identity_cache.py",
        "before": '        if str(_d.get("body_sha256") or "") '
                  '!= str(rec.get("body_sha256") or ""):',
        "after": "        if False:",
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [696],
    },
    {
        "why": "★AIごとの判断を控えに残さない（名前を並べるだけに戻す）"
               "（★片方が実行されていなくても同じ形になる＝"
               "実行漏れ・配線切れに気づけない★＝Codexの指摘1）★",
        "file": "scripts/maker_identity_cache.py",
        "before": "    _dec = rec.get(\"decisions\")",
        "after": "    _dec = {k: {\"verdict\": rec[\"verdict\"],"
                 " \"why\": rec[\"why\"],"
                 " \"body_sha256\": rec[\"body_sha256\"]}"
                 " for k in ALLOWED_AGREERS}",
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [696],
    },
    {
        "why": "★観測した状態を見ずに、符丁だけを信じる"
               "（★同定器が食い違いを観測しながら符丁を付け忘れる退行で、"
               "また黙って採用に戻る★＝Codexの指摘3）★",
        "file": "scripts/add_machine_run.py",
        "before": '        if r.get("identity_ok") and not (r.get("reason_codes") or []) \\'
                  + chr(10) + '                and _mc_state in (None, "", "MATCH"):',
        "after": '        if r.get("identity_ok") and not (r.get("reason_codes") or []):',
        "run": ["scripts/add_machine_run.py"],
        "issues": [689, 694, 696],
    },
    {
        "why": "★2AI用の道具が、控えの取り込みに失敗しても静かに進む"
               "（★モジュールの削除・構文エラー・初期化失敗が握りつぶされ、"
               "この経路だけ静かに効かなくなる★＝Codexの指摘2）★",
        "file": "scripts/collect_evidence.py",
        "before": "    import maker_identity_cache as _mic" + chr(10)
                  + "    try:",
        "after": "    try:" + chr(10)
                 + "        import maker_identity_cache as _mic" + chr(10)
                 + "    except Exception:" + chr(10)
                 + "        return None" + chr(10)
                 + "    try:",
        "run": ["scripts/collect_evidence.py"],
        "issues": [696],
    },
    {
        "why": "★2AI用の道具が、控えを引く先を見失う"
               "（★例外を握りつぶすので、消えた関数を呼び続けても静かに"
               "効かなくなるだけ＝ソースの文字を見る試験では気づけない★"
               "＝Codexの指摘3）★",
        "file": "scripts/collect_evidence.py",
        "before": "        v = _mic.verdict_for(slug, material_url=url, runtime_page=page)",
        "after": "        v = None",
        "run": ["scripts/collect_evidence.py"],
        "issues": [696],
    },
    # ─── 2026-09-17・材料の採否を2AIへ移した（運営者の指示） ──────────
    #   ＞ もうさ、機械的に見るのやめたら？
    #   ＞ シンプルに行かない？ 検索する項目だけ決めてさ、2AIで拾ってくるだけ。
    #   ★外した層の壊し方は消した★（守りそのものが無いので壊せない）。
    #   ★代わりに、残した線を1つずつ壊す★＝ここが歯止めの全部。
    {
        "why": "★古い形（機械が意味を判定していた前提の）控えを、そのまま使う"
               "（★移行の分岐を作らないと決めたのに、古い判断が効き続ける★）★",
        "file": "scripts/maker_identity_cache.py",
        "before": '    if rec.get("proof_profile") is not None:',
        "after": "    if False:",
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [696],
    },
    {
        "why": "★判断したときの本文の指紋を求めない"
               "（★題の分解をやめた代わりの「同じものを見ている」保証が消える"
               "＝ページが書き換わっても古い判断が効く★）★",
        "file": "scripts/maker_identity_cache.py",
        "before": '    if len(_sha) != 64 or any(c not in "0123456789abcdef" for c in _sha):',
        "after": "    if False:",
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [696],
    },
    {
        "why": "★なぜそう決めたかの記録を求めない"
               "（★あとから何を根拠に決めたか追えなくなる★）★",
        "file": "scripts/maker_identity_cache.py",
        "before": '    if len(str(rec.get("why") or "").strip()) < MIN_WHY:',
        "after": "    if False:",
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [696],
    },
    {
        "why": "★対象ページ自身の観測が根拠に無くても控える"
               "（★どのページの採否かがぼやける＝別ページの観測で通せる★）★",
        "file": "scripts/maker_identity_cache.py",
        "before": "    if len(_tgt_ev) != 1:",
        "after": "    if False:",
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [696],
    },
    {
        "why": "★写しの長さの上限を外す"
               "（★規約について運営者が出した『事実の欄だけ』という前提が崩れる★）★",
        "file": "scripts/maker_identity_cache.py",
        "before": "        if len(q1) > MAX_QUOTE:",
        "after": "        if False:",
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [696],
    },
    {
        "why": "★同じ名鑑から2件以上の引用を控えられるようにする（規約の前提）★",
        "file": "scripts/maker_identity_cache.py",
        "before": "    if len(set(per)) != len(per):",
        "after": "    if False:",
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [696],
    },
    {
        "why": "★引用がそのページに在るかを見ない"
               "（★言うだけで通る＝2AIが本文に無い文を根拠にできる"
               "＝いま残っている唯一の『言うだけでは通さない』歯止め★）★",
        "file": "scripts/maker_identity_cache.py",
        "before": "        if q not in body:",
        "after": "        if False:",
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [694, 696],
    },
    {
        "why": "★控えを使うとき「同じ本文を見ているか」を確かめない"
               "（★器を渡さなくても答える＋指紋も比べない＝この2行で1つの守り。相手がページを書き換えても、古い判断が効き続ける★）★",
        "file": "scripts/maker_identity_cache.py",
        "before": ("        if runtime_page is None:" + chr(10)
                   + "            return None" + chr(10)
                   + '        if str(rec.get("body_sha256") or "")'
                   + " != _page_sha(runtime_page):"),
        "after": ("        if False:" + chr(10)
                  + "            return None" + chr(10)
                  + '        if False and str(rec.get("body_sha256") or "")'
                  + " != _page_sha(runtime_page):"),
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [696],
    },
    {
        "why": "★許可証が無くても材料に使う"
               "（★2AIが決めていないページを読む＝採否の判断が誰もいなくなる★）★",
        "file": "scripts/model_code_lookup.py",
        "before": "    if not grant:\n        return False, why",
        "after": "    if not grant:" + chr(10)
                 + '        return True, "OK"',
        "run": ["scripts/model_code_lookup.py", "scripts/add_machine_run.py"],
        "issues": [694, 696],
    },
    {
        "why": "★許可証を本文の指紋で照合しない"
               "（★2AIが見たページと、読取器が読むページが別物になり得る★）★",
        "file": "scripts/model_code_lookup.py",
        "before": "    if _sha not in set(grant):",
        "after": "    if False:",
        "run": ["scripts/model_code_lookup.py"],
        "issues": [696],
    },
    {
        "why": "★2AIが「使わない」と決めた控えを効かせない"
               "（★除外は見え方が変わっても消えない、という決まりが崩れる★）★",
        "file": "scripts/add_machine_run.py",
        "before": '        if v == "REJECT_MATERIAL":',
        "after": "        if False:",
        "run": ["scripts/add_machine_run.py"],
        "issues": [696],
    },
    {
        "why": "★機械が何か見つけたページも、2AIに聞かずにそのまま使う"
               "（★題が別機種に見えるページが黙って材料に入る★）★",
        "file": "scripts/add_machine_run.py",
        "before": _AUTO_ACCEPT_LINES,
        "after": "        if True:\n            accepted.add(_url)",
        "run": ["scripts/add_machine_run.py"],
        "issues": [696],
    },
    {
        "why": "★機械が何か見つけても、2AIへの問いにしない"
               "（★聞かないと、その機種は永久に止まる＝モンハンライズが8晩★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        questions.append({\n            # ★1ページにつき1判断★",
        "after": "        [].append({\n            # ★1ページにつき1判断★",
        "run": ["scripts/add_machine_run.py"],
        "issues": [696],
    },
    {
        "why": "★「2AIが使わないと決めた」と「まだ確かめていない」を混ぜる"
               "（★決着した機種が、永久に『読む先は全部ではありません』になる★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        if u in rejected:\n            continue"
                  "                       # ★2AIが決めた除外＝確定★",
        "after": "        if False:\n            continue",
        "run": ["scripts/add_machine_run.py"],
        "issues": [696],
    },
    # ─── 2026-09-12・直したあとも検査を続ける（Codexの重大指摘）──────
    {
        "why": "★対象を「いまの一覧の中身」で決める"
               "（直した瞬間に対象から外れ、以後の食い違いを誰も見ない）★",
        "file": "scripts/target_display.py",
        "before": "    return slug in NORATE_TARGETS",
        "after": '    return any(w in str(m.get("strategy") or "")'
                 " for w in RATE_WORDS)",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★外してある機種の「未確定」の断り書きを見ない"
               "（名簿に載せるだけだと、消されても気づかない）★",
        "file": "scripts/target_display.py",
        "before": '    miss = [w for w in spec["must"] if w not in strat]',
        "after": "    miss = []",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★回数の行が1つ読めなくても作ってしまう"
               "（一部しか出ていない一覧を「直した」ことにする）★",
        "file": "scripts/target_display.py",
        "before": "            if bad:\n"
                  '                out.append(("★読めない行★", md.get("key")))',
        "after": "            if False:\n"
                 '                out.append(("★読めない行★", md.get("key")))',
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★停止中の判定を「鍵の有無」から「真偽」へ戻す"
               "（公開側は鍵の有無で止めているので食い違う）★",
        "file": "scripts/target_display.py",
        "before": '    return isinstance(conf, dict) and "_disabled" in conf',
        "after": '    return isinstance(conf, dict) and bool(conf.get("_disabled"))',
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★名簿の機種に記事データが在るかを見ない"
               "（無いと機種ページの天井欄が一覧の文で埋まる）★",
        "file": "scripts/target_display.py",
        "before": "        if not os.path.isfile(os.path.join(DETAILS,"
                  ' _slug + ".json")):',
        "after": "        if False:",
        "run": ["scripts/target_display.py"],
    },
    # ─── 2026-09-12・交換率の切替を持たない機種 ─────────────────
    {
        "why": "★画面に出ていない軸（停止中）を狙い目に出す"
               "（押しても使えないものを一覧が約束する）★",
        "file": "scripts/target_display.py",
        "before": '    return isinstance(conf, dict) and "_disabled" in conf',
        "after": "    return False",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★切替なし機種に「チェッカー基準」を付けない"
               "（全交換率に当てはまる値だと読める）★",
        "file": "scripts/target_display.py",
        "before": 'NORATE_PREFIX = "チェッカー基準"',
        "after": 'NORATE_PREFIX = ""',
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★軸が一部しか作れなくても一覧を書き換える"
               "（一部しか出ていない一覧を「直した」ことにする）★",
        "file": "scripts/target_display.py",
        "before": "    if len(got) != len(want):",
        "after": "    if False:",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★一覧が交換率を名乗っていない機種まで書き換える"
               "（別の情報が落ちる）★",
        "file": "scripts/target_display.py",
        "before": "            if not _norate_target(m):\n                continue",
        "after": "            pass",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★言い換え（狙える・即打ち・打ち始め）を見逃す"
               "（サイトで実際に使っている言い方なので、素通りしていた）★",
        "file": "scripts/target_display.py",
        "before": 'CLAIM_WORDS = ("狙", "強め", "候補", "様子見", "着席",',
        "after": 'CLAIM_WORDS = ("狙い目", "強め", "候補", "様子見", "着席",',
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★裸の開始値（50G〜）を見逃す"
               "（語を一つも使わない形が実際に2箱あった）★",
        "file": "scripts/target_display.py",
        "before": "        if START_VALUE.search(val):",
        "after": "        if False:",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★印の無い箱に狙い目が残っていても通す"
               "（天井の箱に古い狙い目が残り、読者に矛盾が見える）★",
        "file": "scripts/target_display.py",
        "before": "    stray = stray_claims(new)",
        "after": "    stray = []",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★見出しで狙い目を名乗る箱を見逃す"
               "（『スルー狙い』は「狙い目」という語を含まない）★",
        "file": "scripts/target_display.py",
        "before": '        if "狙い" in lab:',
        "after": "        if False:",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★R16の配線の検査をやめる"
               "（採取する行を外しても、誰も気づかなくなる）★",
        "file": "scripts/audit_render.py",
        "before": "    return [why for needle, why in R16_WIRING"
                  " if needle not in src]",
        "after": "    return []",
        "run": ["scripts/audit_render.py"],
    },
    # ─── 2026-09-11・review109 で塞いだ穴 ────────────────────────
    {
        "why": "★狙い目の箱の印を採取しない"
               "（採取を外すだけで、印の検査ごと消えていた＝罠③のR16版）★",
        "file": "scripts/audit_render.py",
        "before": '            _roles[_k] = _got["roles"]',
        "after": "            pass",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★交換率ごとの天井を採取しない"
               "（採取を外すだけで、天井の検査ごと消える）★",
        "file": "scripts/audit_render.py",
        "before": '            _ceils[_k] = _got["ceil"]',
        "after": "            pass",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★見出しを部分一致で見る"
               "（別の見出しでも通ってしまう）★",
        "file": "scripts/audit_render.py",
        "before": '            if str(labels[k] or "").strip() != want_lab:',
        "after": '            if want_lab not in str(labels[k] or ""):',
        "run": ["scripts/audit_render.py"],
    },
    # ─── 2026-09-11・review108 で塞いだ穴 ────────────────────────
    {
        "why": "★ひな型を古い予備生成器の形へ戻す"
               "（データが一致していれば点検は緑のままだった）★",
        "file": "machine.html",
        "before": "      const normalText = _hasRate ? _sbr[rateKey]",
        "after": "      const normalText = (_sbr && _sbr[rateKey])"
                 " || buildTargetFromChecker(rateKey); //",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★画面が所有権の印で箱を探すのをやめる"
               "（見出しを変えた瞬間に別の箱を書き換える）★",
        "file": "machine.html",
        "before": '      const roleIndex = boxes.findIndex('
                  'box => box && box.role === "target");',
        "after": "      const roleIndex = -1;",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★画面に所有権の印を出さない"
               "（検査が印を数えられず、手書きの箱を先頭に置かれても気づかない）★",
        "file": "machine.html",
        "before": '      x && x.role ? ` data-role="${x.role}"` : ""}',
        "after": '      "" || ""}',
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★リセットの箱がまた天井を巻き込む"
               "（リセット天井が狙い目で潰れて読者に届かない）★",
        "file": "machine.html",
        "before": '        return lb.includes("リセット") '
                  '&& !lb.includes("天井");',
        "after": '        return lb.includes("リセット");',
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★ひな型の契約を点検が見ない"
               "（画面を描く側を古い形へ戻しても push できる）★",
        "file": "scripts/target_display.py",
        "before": "    tpl = template_problems()",
        "after": "    tpl = []",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★交換率ごとに天井を見ない"
               "（途中の交換率で壊れて最後に戻れば気づかない）★",
        "file": "scripts/audit_render.py",
        "before": "        elif ceils[k] != ceil_before:",
        "after": "        elif False:",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★狙い目の箱の印の数を見ない"
               "（手書きの箱を先頭に置かれて、本物の壊れを見逃す）★",
        "file": "scripts/audit_render.py",
        "before": "        elif roles[k] != 1:",
        "after": "        elif False:",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★作った文が無いのを「通す理由」にする"
               "（移行済みの機種で文が作れていなくても緑）★",
        "file": "scripts/audit_render.py",
        "before": '            ngs.append(f"R16: 交換率 {k} の狙い目の文が'
                  '作られていません")\n            continue',
        "after": "            continue",
        "run": ["scripts/audit_render.py"],
    },
    # ─── 2026-09-11・review107 で塞いだ穴 ────────────────────────
    {
        "why": "★決められない機種が在っても書いてしまう"
               "（一覧だけ直して箱は古いまま＝部分適用）★",
        "file": "scripts/target_display.py",
        "before": ('    if skipped:\n'
                   '        print("★機械では決められない機種があるので、'
                   '何も書きません: %d★"'),
        "after": ('    if False:\n'
                  '        print("★機械では決められない機種があるので、'
                  '何も書きません: %d★"'),
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★印の隣に足された手書きの狙い目の箱を見逃す"
               "（印だけを見ていると、手書きが復活しても点検が緑）★",
        "file": "scripts/target_display.py",
        "before": "        if left:\n            return None, "
                  '"手書きの狙い目の箱が残っています: " + " / ".join(left)',
        "after": "        if False:\n            return None, "
                 '"手書きの狙い目の箱が残っています: " + " / ".join(left)',
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★交換率を切り替えたあとの画面を照合しない"
               "（画面だけ古い作り方へ落ちても誰も気づかない）★",
        "file": "scripts/audit_render.py",
        "before": '        elif str(got).strip() != str(w).strip():',
        "after": '        elif False:',
        "run": ["scripts/audit_render.py"],
    },
    # ─── 2026-09-11・狙い目の文を1か所から作るようにした ───────────
    #   ★どれも「この試験だけが捕まえる」壊し方★（罠㊻）＝
    #   既にある試験でも捕まるなら、新しい試験が働いている証拠にならない。
    {
        "why": "★交換率ごとの値が null で消されていても、土台の値を出す"
               "（JSは何も出さないので、一覧だけに値が現れる）★",
        "file": "scripts/target_display.py",
        "before": ('    if isinstance(br, dict) and isinstance(br.get(rk), dict) \\\n'
                   '            and "good" in br[rk]:\n'
                   '        return _int(br[rk]["good"])'),
        "after": ('    if isinstance(br, dict) and isinstance(br.get(rk), dict) \\\n'
                  '            and _int(br[rk].get("good")) is not None:\n'
                  '        return _int(br[rk]["good"])'),
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★回数系を「いちばん浅い1行」だけにする"
               "（0Gの行ばかりが選ばれ、要約が痩せる）★",
        "file": "scripts/target_display.py",
        "before": "    return [first] if first == deep else [first, deep]",
        "after": "    return [deep]",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★回数系で番兵（設定狙いの99999）を除かない"
               "（「設定狙い99999G〜」が読者に出る）★",
        "file": "scripts/target_display.py",
        "before": "        if g is None or c is None or g >= NO_TARGET:",
        "after": "        if g is None or c is None:",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★狙い目の箱の持ち主を、印ではなく見出しの文字で決める"
               "（見出しを変えて手書きを入れると、点検が素通りする）★",
        "file": "scripts/target_display.py",
        "before": ('    roled = [i for i, b in enumerate(sb or [])\n'
                   '             if isinstance(b, dict) and b.get("role") == BOX_ROLE]\n'
                   '    if roled:\n'
                   '        return roled'),
        "after": "    pass",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★決められない機種が在っても点検を緑にする"
               "（生成できない機種が増えても、関所が静かに通す）★",
        "file": "scripts/target_display.py",
        "before": "    if not machines and not details and not skipped"
                  " and not tpl and not nr:",
        "after": "    if not machines and not details:",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★もう移してある一文を、2回目に「見つからない」と断る"
               "（1回書いたら二度と点検が通らない＝冪等でない）★",
        "file": "scripts/target_display.py",
        "before": "        if text in dv:\n            continue",
        "after": "        if False:\n            continue",
        "run": ["scripts/target_display.py"],
    },
    {
        "why": "★push前の関所から、狙い目の文の点検の呼び出しを外す"
               "（手書きへ戻しても止まらない）★",
        "file": "scripts/pre_push_check.py",
        "before": "    _td_ng = target_check_problem(changed, _hub_run)",
        "after": "    _td_ng = \"\"",
        "run": ["scripts/pre_push_check.py"],
    },
    # ─── 2026-09-01・Codexのレビュー29で塞いだ穴 ─────────────
    {
        "why": "★票の数え方の見張りを黙らせる"
               "（独立2出典の 2 を自前で数える場所が見逃され、土台が崩れる）★",
        "file": "scripts/audit_site.py",
        "before": "    import ast\n    out = []\n    try:\n        tree = ast.parse(src)",
        "after": "    import ast\n    return []\n    try:\n        tree = ast.parse(src)",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★日をまたいだ回まで「大丈夫」にする"
               "（本物の途中死を見逃す＝いちばん見つけにくい壊れ方）★",
        "file": "scripts/add_machine_health.py",
        "before": ("    head = t.split(START_MARK, 1)[0]"
                   " if START_MARK in t else t\n"
                   "    return head.count(END_MARK)"),
        "after": "    return t.count(END_MARK)",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★区分を見たすぐ後で無条件に返す"
               "（＝2026-09-06に実際に起きた形。試験が実データの1機種に"
               "貼り付いていたので、その機種が卒業した日に"
               "『何も試さず緑になる試験』が出た）★",
        "file": "scripts/grow_machine.py",
        "before": '    mode = (_pdz.load_policy() or {}).get("mode")',
        "after": ('    if out["was"] == "AUTO_PENDING":\n'
                  '        return out\n'
                  '    mode = (_pdz.load_policy() or {}).get("mode")'),
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★2AIの確定値を材料へ足すのをやめる"
               "（確定値を載せた機種が毎日『再現できません』で止まる）★",
        "file": "scripts/grow_machine.py",
        "before": '        _added = _cv.merge_into(mat, slug, skip=_rv_gone, rows=_rv.get("rows"))',
        "after": "        _added = []",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育てる側で出典を取り直すのをやめる"
               "（控えを手で書き換えても、育てる経路だけは公開できた型）★",
        "file": "scripts/grow_machine.py",
        "before": ('        _rv = _cv.reverify(slug, '
                   'name=vo.get("identity_name") or name,\n'
                   '                           official_url=url, '
                   'detail=True)'),
        "after": '        _rv = {"invalid": [], "review": [], "gone": []}',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★取り直しに、その機種の名前ではなく空を渡す"
               "（別機種の控えで照合できてしまう）★",
        "file": "scripts/grow_machine.py",
        "before": '        _rv = _cv.reverify(slug, name=vo.get("identity_name") or name,',
        "after": '        _rv = _cv.reverify(slug, name="",',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★見送った項目・2AIの新しい答えがある機種も、間隔が来るまで待たせる"
               "（運営者「順番回ってくるまで放置とかないように」・ssb1 が7日待った型）★",
        "file": "scripts/grow_machine.py",
        "before": '            if _drift:\n                first.append(m["slug"])',
        "after": '            if False:\n                first.append(m["slug"])',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★見送った・答えが来た機種を、先頭ではなく後ろに並べる"
               "（締切の11:00までに届かない）★",
        "file": "scripts/grow_machine.py",
        "before": "    return first + out",
        "after": "    return out + first",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★確定値の変化を読めない機種を、先に見る側へ倒さない"
               "（読めないあいだ見送りの印も答えも見落とす）★",
        "file": "scripts/grow_machine.py",
        "before": "                _drift = True",
        "after": "                _drift = False",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★先に見る組の中を、最後に試した日の古い順に並べない"
               "（詰まった機種が毎朝先頭を占め、まだ試していない答えに届かない）★",
        "file": "scripts/grow_machine.py",
        "before": '    first.sort(key=lambda s: str(_tr.get(s) or ""))',
        "after": "    pass",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育てる対象を先頭10件だけ出す（手順書は出た対象を順に処理するので11件目から漏れる）★",
        "file": "scripts/grow_machine.py",
        "before": '        print(f"育てる対象: {len(tg)}機種 " + " ".join(tg))',
        "after": '        print(f"育てる対象: {len(tg)}機種 " + " ".join(tg[:10]))',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★試した日を控えない（先に見る組の順番が回らない）★",
        "file": "scripts/grow_machine.py",
        "before": "    mark_tried(a.slug, _dt.date.today())\n",
        "after": "    pass\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★読み比べて足すものが無い回は、見送った項目があっても見た日を進める（印が書けないと7日待ちに戻る）★",
        "file": "scripts/grow_machine.py",
        "before": '            if not got.get("cv_gone"):\n                mark_checked(a.slug, _dt.date.today())',
        "after": '            if True:\n                mark_checked(a.slug, _dt.date.today())',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★書けた回は、見送った項目があっても見た日を進める（印が書けないと7日待ちに戻る）★",
        "file": "scripts/grow_machine.py",
        "before": '        if not r.get("cv_gone"):\n            mark_checked(a.slug, _dt.date.today())',
        "after": '        if True:\n            mark_checked(a.slug, _dt.date.today())',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★止まったままの直しの記録がある機種も、直近10日に点検していれば飛ばす（順番が回るまで放置）★",
        "file": "scripts/popular_machines.py",
        "before": "        if last and last >= lim and s not in stuck_set:",
        "after": "        if last and last >= lim:",
        "run": ["scripts/popular_machines.py"],
    },
    {
        "why": "★店舗数：はじめて読めなかった機種を次の回に先頭で取り直さない（いつもの順番まで待つ）★",
        "file": "scripts/hall_presence.py",
        "before": "    bound.sort(key=lambda su: (0 if _fl.get(su[0]) == 1 else 1,",
        "after": "    bound.sort(key=lambda su: (1,",
        "run": ["scripts/hall_presence.py"],
    },
    {
        "why": "★店舗数：取れても続けて読めなかった回数を消さない（次に1回読めないと先頭に戻らない）★",
        "file": "scripts/hall_presence.py",
        "before": "        _fl.pop(s, None)\n        old = (old_e or {}).get(\"stores\")",
        "after": "        old = (old_e or {}).get(\"stores\")",
        "run": ["scripts/hall_presence.py"],
    },
    {
        "why": "★導入日：はじめて読めなかった機種を次の回に先頭で取り直さない（いつもの順番まで待つ）★",
        "file": "scripts/legacy_release.py",
        "before": "    cands.sort(key=lambda su: (0 if _fl.get(su[0]) == 1 else 1,",
        "after": "    cands.sort(key=lambda su: (1,",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★導入日：取れても続けて読めなかった回数を消さない★",
        "file": "scripts/legacy_release.py",
        "before": "        _fl.pop(s, None)",
        "after": "        pass",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★モード一覧：読めなかった・止まった機種を、まだやっていない機種より後ろへ回す★",
        "file": "scripts/mode_queue.py",
        "before": "    return (retry + rest)[:max(0, n)]",
        "after": "    return (rest + retry)[:max(0, n)]",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モード一覧：続けて何回読めなくても毎朝先頭でやり直す（枠を占める）★",
        "file": "scripts/mode_queue.py",
        "before": '             and int((tried.get(s) or {}).get("fails") or 1) == 1',
        "after": "             and True",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モード一覧：続けて読めなかった回数を数えない★",
        "file": "scripts/mode_queue.py",
        "before": '                        if str(_pv.get("result", "")) in TRANSIENT_RESULTS else 1)',
        "after": "                        if False else 1)",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★止めた欄：道具が止まった機種を、翌日に先頭でやり直さない（7日待つ）★",
        "file": "scripts/checker_verdict.py",
        "before": "            got.append((-1, last, i, s))",
        "after": "            got.append((rank.get(s, 10 ** 6), \"\", i, s))",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★その他の担当順：止まった直しを見張り番と同じ14日で拾う（昨日止まった直しが2週間先頭に来ない）★",
        "file": "scripts/popular_machines.py",
        "before": "        stuck_slugs = [x.get(\"slug\") for x in _rj.stuck(days=OTHERS_STUCK_DAYS)]",
        "after": "        stuck_slugs = [x.get(\"slug\") for x in _rj.stuck()]",
        "run": ["scripts/popular_machines.py"],
    },
    {
        "why": "★導入日：朝の担当の回で読めなかった機種を、夕方の取り直しに入れない（絞り込みで候補から消える）★",
        "file": "scripts/legacy_release.py",
        "before": "            if u9 and _ID_RE.match(u9):\n                cands.append((s9, u9))",
        "after": "            if False:\n                cands.append((s9, u9))",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★モード一覧：先に待っていた失敗を、あとの失敗が追い越す★",
        "file": "scripts/mode_queue.py",
        "before": "    retry.sort(key=lambda s: str((tried.get(s) or {}).get(\"at\", \"\")))",
        "after": "    pass",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★止めた欄：先に待っていた失敗を、あとの失敗が追い越す★",
        "file": "scripts/checker_verdict.py",
        "before": "            got.append((-1, last, i, s))",
        "after": "            got.append((-1, \"\", i, s))",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★ランキング点検：前の日にはじめてやり切れなかった件を、まだ試していない件の後ろへ回す★",
        "file": "scripts/ranking_queue.py",
        "before": "    return (first + fresh + mixed)[:max(0, n - done_today)]",
        "after": "    return (fresh + mixed + first)[:max(0, n - done_today)]",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★ランキング点検：続けてやり切れなかった回数を数えない（何回でも毎日先頭）★",
        "file": "scripts/ranking_queue.py",
        "before": "if str(e.get(\"result\") or \"\") in AGAIN_RESULTS else 1",
        "after": "if False else 1",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★リセット期待値：前の日にはじめてやり切れなかった機種を、まだ試していない機種の後ろへ回す★",
        "file": "scripts/reset_ev.py",
        "before": "    return (first + fresh + mixed)[:max(0, n)]",
        "after": "    return (fresh + mixed + first)[:max(0, n)]",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値：続けてやり切れなかった回数を数えない★",
        "file": "scripts/reset_ev.py",
        "before": "if _prev.get(\"result\") in TRY_RESULTS else 1",
        "after": "if False else 1",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★新台の待ち行列：見つけ直しで「最後に試した日」を進める（着手できなかった機種が先頭から外れる）★",
        "file": "scripts/pending_machines.py",
        "before": "        it[\"tries\"] = int(it.get(\"tries\", 0)) + 1\n",
        "after": "        it[\"tries\"] = int(it.get(\"tries\", 0)) + 1\n        it[\"last_try\"] = _today()\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★ランキング点検：前の日の割り当てで手を付けられなかった件を、今日に引き継がない★",
        "file": "scripts/ranking_queue.py",
        "before": "    got = (carry + [it for it in pick(n, items, store, today) if it not in carry])[:max(0, n)]",
        "after": "    got = pick(n, items, store, today)",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★リセット期待値：前の日の割り当てで手を付けられなかった機種を、今日に引き継がない★",
        "file": "scripts/reset_ev.py",
        "before": "        chosen = (carry + [s for s in pick(PER_DAY, items, store, today) if s not in carry])[:PER_DAY]",
        "after": "        chosen = pick(PER_DAY, items, store, today)",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：2人の画像の読みが違っても受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "    if len({tuple(flat(r[k]) for k in READ_KEYS) for r in reads.values()}) != 1:",
        "after": "    if False:",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：読み手が判断者の2人とそろっていなくても受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "    if not isinstance(reads, dict) or set(reads) != set(judges) or len(reads) < 2:",
        "after": "    if not isinstance(reads, dict):",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：画像のセルの読みが決定の金額と違っても受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "    if type(ev) is int and any(cell_amount(x[\"cell\"]) != ev for x in rs):",
        "after": "    if False:",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：見出しの読みに5.6が無くても受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "    if not all(_RATE56.search(unicodedata.normalize(\"NFKC\", x[\"header\"])) for x in rs):\n        out.append(\"画像の見出しの読みに",
        "after": "    if False:\n        out.append(\"画像の見出しの読みに",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：題にも alt にもリセットの語が無い画像を受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "    if not (all(_has_reset_word(x[\"title\"]) for x in rs) or _has_reset_word(alt) or _shortening_ok(q)):",
        "after": "    if False:",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：取り直したページに載っていない画像を受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "    if img[\"url\"] not in imgs:\n        raise EvError(\"その画像は、取り直したページに載っていません",
        "after": "    if False:\n        raise EvError(\"その画像は、取り直したページに載っていません",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：画像の alt がページと違っても受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "    if flat(imgs[img[\"url\"]]) != flat(img[\"alt\"]):",
        "after": "    if False:",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：取り直した画像の指紋が2AIの読んだものと違っても受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "    if \"sha256:\" + hashlib.sha256(body).hexdigest() != img[\"sha256\"]:",
        "after": "    if False:",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：画像の到達先が別のサイトでも受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "    if _site_of(final) != site:\n        raise EvError(\"画像の到達先が、ページと同じサイトではありません\")\n    if \"sha256:\"",
        "after": "    if False:\n        raise EvError(\"画像の到達先が、ページと同じサイトではありません\")\n    if \"sha256:\"",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：画像の記録でも文字の引用（行・見出し）を混ぜて受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "            if not isinstance(q, dict) or set(q) - {SHORT_KEY} != set(IMAGE_QUOTE_KEYS):",
        "after": "            if not isinstance(q, dict):",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：書けたあと読み終えた画像を消さない★",
        "file": "scripts/reset_ev.py",
        "before": "        image_clean(slug, image_dir)\n",
        "after": "        pass\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：消すときに似た名前の別の機種の画像まで消す★",
        "file": "scripts/reset_ev.py",
        "before": "                slug and not re.match(r\"^%s_[0-9a-f]{8}\\.[a-z]+$\" % re.escape(slug), name)):",
        "after": "                slug and not name.startswith(slug + \"_\")):",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：セルの読みに金額が2つあっても、含まれていれば受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "    m = _CELL.match(t)\n",
        "after": "    m = re.search(r\"([-▲+]?)(\\d{1,3}(?:,\\d{3})+|\\d+)円\", t)\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：image が null のとき文字の道へ落とす（記録を書く段で落ちる）★",
        "file": "scripts/reset_ev.py",
        "before": "        if \"image\" in rec:          # ★有無は鍵で決める★",
        "after": "        if img is not None:          # ★有無は鍵で決める★",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：同じ画像URLに違う alt が付いていても、先の alt で受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "        if u in found and found[u] is not None and flat(found[u]) != flat(alt):\n            found[u] = None\n",
        "after": "        if False:\n            found[u] = None\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：picture の外の source（video など）も、後ろの img の alt で画像として数える★",
        "file": "scripts/reset_ev.py",
        "before": "            elif tag == \"source\" and self.in_picture:",
        "after": "            elif tag == \"source\":",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：template の中の画像も数える★",
        "file": "scripts/reset_ev.py",
        "before": "            if self.skip:\n                return\n",
        "after": "            if False:\n                return\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：読み終えた画像を消せないと、書けたのに10を返さない★",
        "file": "scripts/reset_ev.py",
        "before": "        except OSError as e:\n            # ★消せなくても書けた結果は変えない★",
        "after": "        except ZeroDivisionError as e:\n            # ★消せなくても書けた結果は変えない★",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★画像を取る口：中身がその種類の画像の頭で始まるかを見ない★",
        "file": "scripts/new_machine_watch.py",
        "before": "        \"image/png\": b.startswith(b\"\\x89PNG\\r\\n\\x1a\\n\"),",
        "after": "        \"image/png\": True,",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：見出しの5.6を部分一致で見る（15.6・156 を通す）★",
        "file": "scripts/reset_ev.py",
        "before": "_RATE56 = re.compile(r\"(?<![\\d.])(?:5\\.6|56)枚\")",
        "after": "_RATE56 = re.compile(r\"(?:5\\.6|56)\")",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：セルの空白を全部詰めてから読む（「-40 17円」を -4017 と読む）★",
        "file": "scripts/reset_ev.py",
        "before": "    t = unicodedata.normalize(\"NFKC\", str(cell or \"\")).strip().replace(\"−\", \"-\")",
        "after": "    t = flat(cell).replace(\"−\", \"-\")",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：picture の中の source の src も画像の候補にする★",
        "file": "scripts/reset_ev.py",
        "before": "                self.pending += self._urls(a, with_src=False)",
        "after": "                self.pending += self._urls(a)",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★通信の名簿：purpose_paths が null なら書いていないのと同じに扱う（画像の用途が記事の道筋へ戻る）★",
        "file": "scripts/automation_policy.py",
        "before": "    if any(x not in (pp or {}) for x in img):",
        "after": "    if pp is None:\n        return\n    if any(x not in (pp or {}) for x in img):",
        "run": ["scripts/automation_policy.py"],
    },
    {
        "why": "★通信の名簿：画像の用途があっても purpose_paths が無ければそのまま読む★",
        "file": "scripts/automation_policy.py",
        "before": "        if img:\n            raise PolicyError(f\"{h}: 画像の用途 {img[0]} には",
        "after": "        if False:\n            raise PolicyError(f\"{h}: 画像の用途 {img[0]} には",
        "run": ["scripts/automation_policy.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：見出しの5.6のあとに「枚」が無くても通す（56G・5.6% を交換率と読む）★",
        "file": "scripts/reset_ev.py",
        "before": "_RATE56 = re.compile(r\"(?<![\\d.])(?:5\\.6|56)枚\")",
        "after": "_RATE56 = re.compile(r\"(?<![\\d.])(?:5\\.6|56)(?![\\d.])\")",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：セルを1人目の読みだけで確かめる（2人目の「-40 17円」を見逃す）★",
        "file": "scripts/reset_ev.py",
        "before": "any(cell_amount(x[\"cell\"]) != ev for x in rs)",
        "after": "cell_amount(rs[0][\"cell\"]) != ev",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：srcset をURLの中の「,」でも切る（ページに無いURLが候補になる）★",
        "file": "scripts/reset_ev.py",
        "before": "        if url.endswith(\",\"):\n            url = url.rstrip(\",\")\n",
        "after": "        if \",\" in url:\n            out += [x for x in url.split(\",\") if x]\n            continue\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★通信の名簿：検査していない名簿を直接渡されると、画像の用途が記事の道筋へ戻る★",
        "file": "scripts/automation_policy.py",
        "before": "    if str(purpose).endswith(\"_image\") and not pp.get(purpose):",
        "after": "    if False:",
        "run": ["scripts/automation_policy.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：見出しの空白を詰めてから5.6を探す（「設定1 5.6枚」を落とし「5 6枚」を通す）★",
        "file": "scripts/reset_ev.py",
        "before": "    if not all(_RATE56.search(unicodedata.normalize(\"NFKC\", x[\"header\"])) for x in rs):",
        "after": "    if not all(_RATE56.search(flat(x[\"header\"])) for x in rs):",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：相対URLの画像を転送前のURLで解決する★",
        "file": "scripts/reset_ev.py",
        "before": "    return _FINAL.get(page_url) or page_url\n",
        "after": "    return page_url\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値（画像の表）：見出しを1人目の読みだけで確かめる（並び順で結果が変わる）★",
        "file": "scripts/reset_ev.py",
        "before": "    if not all(_RATE56.search(unicodedata.normalize(\"NFKC\", x[\"header\"])) for x in rs):",
        "after": "    if not _RATE56.search(unicodedata.normalize(\"NFKC\", rs[0][\"header\"])):",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★導入日の2AIの判断：判断が無くても、カレンダーの日付を使ってよいと言う★",
        "file": "scripts/release_verdict.py",
        "before": "    return month_verdict(machine_id, day, \"\", path, today) == \"CONFIRM\"\n",
        "after": "    return month_verdict(machine_id, day, \"\", path, today) != \"UNDECIDED\"\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★導入日の2AIの判断：カレンダーの日付が変わっても前の判断を使い続ける★",
        "file": "scripts/release_verdict.py",
        "before": "    if rec.get(\"machine_id\") != mid or rec.get(\"day\") != day:\n",
        "after": "    if rec.get(\"machine_id\") != mid:\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★導入日の2AIの判断：「未定」の判断が7日で切れない★",
        "file": "scripts/release_verdict.py",
        "before": "        if not 0 <= (t - _dt.date.fromisoformat(at)).days < UNDECIDED_DAYS:\n",
        "after": "        if not 0 <= (t - _dt.date.fromisoformat(at)).days:\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★導入日の2AIの判断：控えが読めないとき、使ってよいと言う★",
        "file": "scripts/release_verdict.py",
        "before": "    except Unreadable:\n        return \"\", {}\n",
        "after": "    except Unreadable:\n        return \"CONFIRM\", {}\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★導入日の2AIの判断：判断者の組を見ない★",
        "file": "scripts/release_verdict.py",
        "before": "            or not _cv.judges_exact(_by):\n",
        "after": "            or False:\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：判断が無い日付まで「未定」扱いにする★（2026-12-21）",
        "file": "scripts/release_verdict.py",
        "before": "    return verdict(machine_id, day, path, today) == \"UNDECIDED\"\n",
        "after": "    return verdict(machine_id, day, path, today) != \"CONFIRM\"\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：導入4日前から問う（番兵の3日前とずれる）★（2026-12-21）",
        "file": "scripts/release_verdict.py",
        "before": "    return (_dt.date.fromisoformat(day) - t).days <= ALERT_DAYS\n",
        "after": "    return (_dt.date.fromisoformat(day) - t).days <= ALERT_DAYS + 1\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：機種ページの読み取りが「延期・未定」の記録を見ない★（2026-12-21・ドラゴンズドグマ2）",
        "file": "scripts/dmm_machine.py",
        "before": "        if _rv_d.page_day_undecided(said or str(want_id), rel):\n",
        "after": "        if False:\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：まだ一度も記事づくりを試していない新台にまで問う★（2026-12-21・Codex review434 の5）",
        "file": "scripts/add_machine_run.py",
        "before": "    if len(day) != 10 or _runs < 1:\n",
        "after": "    if len(day) != 10:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：試した回数を tries で数える（待ち行列に入っただけで1）★（Codex review434 の5）",
        "file": "scripts/add_machine_run.py",
        "before": "        _runs = int((work or {}).get(\"runs\") if runs is None else runs or 0)\n",
        "after": "        _runs = int((work or {}).get(\"tries\") if runs is None else runs or 0)\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：聞いた晩に答えを待たない★（Codex review434 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "    work[\"asked_page_day\"] = day\n",
        "after": "    pass\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：答えが付いても待つ印を外さない★（Codex review435 の4）",
        "file": "scripts/add_machine_run.py",
        "before": "    if not mid or _rv.verdict(mid, day, today=today) != \"\":\n        work.pop(\"asked_page_day\", None)\n        return False\n",
        "after": "    if not mid:\n        work.pop(\"asked_page_day\", None)\n        return False\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：延期と記録した機種ページの日付で「未定」の印を付け、日付を消す★（Codex review434 の3）",
        "file": "scripts/add_machine_run.py",
        "before": "    if page_day:\n        # ★★機種ページには日付があり",
        "after": "    if False:\n        # ★★機種ページには日付があり",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：発見が、延期と記録した機種ページの日付で「未定」の印を付ける★（Codex review434 の3）",
        "file": "scripts/dmm_discover.py",
        "before": "        if (isinstance(e, _dm.ReleaseUndecided) and not isinstance(e, _dm.PageDayUndecided)\n",
        "after": "        if (isinstance(e, _dm.ReleaseUndecided)\n",
        "run": ["scripts/dmm_discover.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵が機種ページの日付への判断を照会しない★（Codex review434 の3）",
        "file": "scripts/add_machine_health.py",
        "before": "                and _rv.page_day_undecided(_mid_c.group(1), _rel_a,\n",
        "after": "                and False and _rv.page_day_undecided(_mid_c.group(1), _rel_a,\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵が release_tbd だけの行を「未定」の道へ回す（機種ページの日付を見ない）★（Codex review434 の3）",
        "file": "scripts/add_machine_health.py",
        "before": "        _page_tbd = bool(it.get(\"page_undecided\") or (it.get(\"release_tbd\") and not it.get(\"page_release\")))\n",
        "after": "        _page_tbd = bool(it.get(\"page_undecided\") or it.get(\"release_tbd\"))\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：別の日付の CONFIRM で古い日付の判断が消える（機種ごとに1件）★（Codex review434 の1）",
        "file": "scripts/release_verdict.py",
        "before": "    d[\"verdicts\"][_key(rec[\"machine_id\"], rec[\"day\"])] = rec\n",
        "after": "    d[\"verdicts\"][rec[\"machine_id\"]] = rec\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：延期と記録した日付でも、2AIが正しいと決めた別のカレンダーの日付を使わない★（Codex review434 の1）",
        "file": "scripts/dmm_machine.py",
        "before": "            if _cal_d and _cal_d != rel and _rv_d.calendar_ok(said or str(want_id), _cal_d):\n",
        "after": "            if False:\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：聞いた晩も「導入日を確かめた」として60日の打ち切りに当てる★（Codex review435 の5）",
        "file": "scripts/add_machine_run.py",
        "before": "    work[\"asked_page_day\"] = day\n    work.pop(\"release_checked\", None)\n",
        "after": "    work[\"asked_page_day\"] = day\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：延期と記録した日付の晩、カレンダーの新しい日付を2AIに聞かない★（Codex review435 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "        if cal and cal != page_day and _rv.month_verdict(mid, cal, \"\") == \"\":\n",
        "after": "        if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：カレンダーの日付で読んだ晩、延期と記録した機種ページの日付を残さない★（Codex review435 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "    if _overruled:\n        _pend.note_page_date(work, _overruled)\n",
        "after": "    if False:\n        _pend.note_page_date(work, _overruled)\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：カレンダーの日付で読んだ晩、「未定」の印を付けて機種ページの日付を消す★（Codex review435 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "    _pend.note_page_release(work, bool(got.get(\"release_from_calendar\")) and not _overruled)\n",
        "after": "    _pend.note_page_release(work, bool(got.get(\"release_from_calendar\")))\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：機種ページの読み取りが、カレンダーの日付で読んだとき延期と記録した日付を返さない★（Codex review435 の2）",
        "file": "scripts/dmm_machine.py",
        "before": "                page_overruled = rel\n                rel, from_cal = _cal_d, True\n",
        "after": "                page_overruled = \"\"\n                rel, from_cal = _cal_d, True\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：発見が延期と記録された機種ページの日付を持ち帰らない★（Codex review435 の3）",
        "file": "scripts/dmm_discover.py",
        "before": "            out[\"page_day_undecided\"] = e.page_day\n",
        "after": "            pass\n",
        "run": ["scripts/dmm_discover.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵が、延期と記録済みの行でカレンダーの新しい日付を見ない★（Codex review435 の1）",
        "file": "scripts/add_machine_health.py",
        "before": "            if len(_cd) == 10 and _cd != _rel_a and _cfresh and _td_pd <= _cd and not far_from_release(_cd, today):\n",
        "after": "            if False:\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：取れない晩、延期と記録した日付の行でカレンダーの新しい日付を問わない★（Codex review436 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "        if _cal and len(_pr_e) == 10 and _cal != _pr_e:\n",
        "after": "        if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：延期と記録した機種ページの日付が残っていても記事づくりへ進む★（Codex review436 の3）",
        "file": "scripts/add_machine_run.py",
        "before": "        if _awaiting_page_day(work) or _page_day_held(work):\n",
        "after": "        if _awaiting_page_day(work):\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：正しいと決めた別のカレンダーの日付があっても止める★（Codex review436 の3）",
        "file": "scripts/add_machine_run.py",
        "before": "    return not (cal and cal != pr and _rv.calendar_ok(mid, cal, today=today))\n",
        "after": "    return True\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：機種ページが「未定」に変わっても聞いた印を残す★（Codex review436 の4）",
        "file": "scripts/add_machine_run.py",
        "before": "    work.pop(\"asked_page_day\", None)      # ★2AIの答えが付いた・聞いた日付はもう出ていない（Codex review436 の4）★\n",
        "after": "",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵が、機種ページの日付が遠いと延期と記録済みの判定を見ない★（Codex review436 の2）",
        "file": "scripts/add_machine_health.py",
        "before": "        if (not _cal_only and _mid_c and len(_rel_a) == 10\n                and _rv.page_day_undecided(",
        "after": "        if (not _cal_only and _mid_c and len(_rel_a) == 10 and not far_from_release(_rel_a, today)\n                and _rv.page_day_undecided(",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：初めて聞くべき晩に機種ページを取れないと聞かない★（Codex review437 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "            _ask_page_day(work, mid, {\"release_date\": _pr_e}, unread=True)\n",
        "after": "            pass\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：確かめ済みのカレンダーの日付があっても前の晩の「未定」で止める★（Codex review437 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "        if work.get(\"release_tbd\") and _page_day_released(work):\n",
        "after": "        if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：機種ページが「未定」の行でも、カレンダーの日付で「未定」の印を外す★（Codex review437 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "    if (work or {}).get(\"page_undecided\") or len(pr) != 10 or not mid",
        "after": "    if len(pr) != 10 or not mid",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：発見で機種ページが別の日付・「未定」になっても聞いた印を残す★（Codex review437 の3）",
        "file": "scripts/dmm_discover.py",
        "before": "    if got.get(\"page_undecided\") is True or any(x and x != asked for x in shown):\n",
        "after": "    if False:\n",
        "run": ["scripts/dmm_discover.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：発見で、取れない晩にも聞いた印を外す★（Codex review437 の3）",
        "file": "scripts/dmm_discover.py",
        "before": "    if got.get(\"page_undecided\") is True or any(x and x != asked for x in shown):\n",
        "after": "    if True:\n",
        "run": ["scripts/dmm_discover.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：発見がカレンダーの日付で読めた晩、延期と記録した機種ページの日付を「未定」にする★（Codex review435 の2）",
        "file": "scripts/dmm_discover.py",
        "before": "    out[\"page_undecided\"] = bool(got.get(\"release_from_calendar\")) and not got.get(\"page_day_overruled\")\n",
        "after": "    out[\"page_undecided\"] = bool(got.get(\"release_from_calendar\"))\n",
        "run": ["scripts/dmm_discover.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：発見がカレンダーの日付で読めた晩、延期と記録した機種ページの日付を持ち帰らない★（Codex review435 の2）",
        "file": "scripts/dmm_discover.py",
        "before": "        out[\"page_day_undecided\"] = got[\"page_day_overruled\"]\n",
        "after": "        pass\n",
        "run": ["scripts/dmm_discover.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認で初めて読めた近い日付を2AIに聞かずに進む★（Codex review438 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "        if _asked_pd == \"page\":\n",
        "after": "        if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認で聞くかを、今晩増やしたあとの回数で決める★（Codex review438 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "                      page_day_work=work, page_day_runs=_runs_before)",
        "after": "                      page_day_work=work, page_day_runs=work.get(\"runs\"))",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：同じ日付を正しいと決め直しても前の晩の「未定」で止める★（Codex review438 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "    if _page_day_confirmed(work, today):\n        return True\n",
        "after": "",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：2AIの答えを待つ機種を永久に止めて待ち行列から外す★（Codex review439 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "        if _blocker_code(res) in (\"RELEASE_ASK_2AI\", \"RELEASE_TBD\", \"RELEASE_HOLD\"):\n            continue\n",
        "after": "",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：新しく入った行（runs なし）の回数を0と読まない★（Codex review439 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "        _runs_before = work.get(\"runs\") or 0\n",
        "after": "        _runs_before = work.get(\"runs\")\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認で読めた機種ページの日付を待ち行列に残さない★（Codex review439 の3）",
        "file": "scripts/add_machine_run.py",
        "before": "    if page_day_work is not None and _mid_pd:\n        page_day_work.pop(\"release_tbd\", None)\n",
        "after": "    if False:\n        page_day_work.pop(\"release_tbd\", None)\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認で導入日が未定と分かった機種を永久に止める★（Codex review440 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "        if _blocker_code(res) in (\"RELEASE_ASK_2AI\", \"RELEASE_TBD\", \"RELEASE_HOLD\"):\n",
        "after": "        if _blocker_code(res) in (\"RELEASE_ASK_2AI\", \"RELEASE_HOLD\"):\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認が導入日の未定をふつうの失敗と混ぜる★（Codex review440 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "            out[\"release_undecided\"] = str(getattr(e, \"page_day\", \"\") or \"\") or True\n",
        "after": "            pass\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認で未定と分かっても材料集めへ進む★（Codex review440 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "    if _und_pd:\n        if page_day_work is not None and _mid_pd:\n",
        "after": "    if False:\n        if page_day_work is not None and _mid_pd:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認で未定と分かっても「未定」の印を付けない★（Codex review440 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "            _absorb_undecided(page_day_work, _mid_pd, ",
        "after": "            (lambda *a_: None)(page_day_work, _mid_pd, ",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認でも、別の機種の名前のページの「未定」を信じる★（Codex review440 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "        if isinstance(e, _dm.ReleaseUndecided) and _dm.name_matches(str(getattr(e, \"heading\", \"\") or \"\"), name,\n",
        "after": "        if isinstance(e, _dm.ReleaseUndecided) and True or _dm.name_matches(str(getattr(e, \"heading\", \"\") or \"\"), name,\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認の証拠に、延期と記録した機種ページの日付を残さない★（Codex review440 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "        **({\"page_day_overruled\": got[\"page_day_overruled\"]} if got.get(\"page_day_overruled\") else {}),\n",
        "after": "",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認でカレンダーの日付で読んだ晩、延期と記録した機種ページの日付を待ち行列に残さない★（Codex review440 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "                        \"page_day_overruled\": str(got.get(\"page_day_overruled\") or \"\")}\n",
        "after": "                        \"page_day_overruled\": \"\"}\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認で照合を通った日付を、後の検査で落ちたときに渡さない★（Codex review441 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "    out[\"page_read\"] = {\"dmm_machine_id\": mid, \"release_date\": out[\"release\"],\n",
        "after": "    out[\"_page_read_off\"] = {\"dmm_machine_id\": mid, \"release_date\": out[\"release\"],\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：本人性確認で「未定」と分かったとき機種IDを渡さない★（Codex review441 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "            out[\"page_read\"] = {\"dmm_machine_id\": mid}\n",
        "after": "            pass\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：機種ページが年月までのとき、同じ月のカレンダーの日付だけで🔴にする★（Codex review442 の2）",
        "file": "scripts/add_machine_health.py",
        "before": "        _cal_only = bool(_mid_c) and len(_pr_h) < 10\n",
        "after": "        _cal_only = bool(_mid_c) and not _pr_h\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：機種ページが年月までのとき、カレンダーの近い日付を2AIに聞かない★（Codex review442 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "        if _cal_m and (_rv_m.page_day_near(_cal_m) or not _cal_m.startswith(_rd)) \\\n                and _rv_m.month_verdict(mid, _cal_m, _rd) == \"\":\n",
        "after": "        if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：初めての晩に新台の範囲外の日付で永久に止める★（Codex review442 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "        _oor_h = any(\"新台の範囲外\" in str(p_) for p_ in vo.get(\"problems\") or [])\n",
        "after": "        _oor_h = False\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：翌晩に聞くとした機種を永久停止の判定へ入れる★（Codex review442 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "        if _blocker_code(res) in (\"RELEASE_ASK_2AI\", \"RELEASE_TBD\", \"RELEASE_HOLD\"):\n",
        "after": "        if _blocker_code(res) in (\"RELEASE_ASK_2AI\", \"RELEASE_TBD\"):\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：年月までの機種ページで、取れない晩にカレンダーの近い日付を聞かない★（Codex review443 の1）",
        "file": "scripts/add_machine_run.py",
        "before": "        if len(_pr_e) == 7 and _cal:\n",
        "after": "        if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：年月までの機種ページでカレンダーの日付を聞いた晩に、範囲外で永久に止める★（Codex review443 の2）",
        "file": "scripts/add_machine_run.py",
        "before": "            _asked = _asked or \"calendar\"\n",
        "after": "            pass\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵が、2日より前に見た（カレンダーから消えた）日付を使う★（Codex review443 の4・代役 review446）",
        "file": "scripts/add_machine_health.py",
        "before": "        _cal_use = len(_cal_raw) == 10 and _fresh_cu and (not _pr_h or len(_pr_h) == 7)\n",
        "after": "        _cal_use = len(_cal_raw) == 10 and (not _pr_h or len(_pr_h) == 7)\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★導入日の2AIの判断：年月までの機種ページを取れなかった晩の問いに、前に見た年月を書かない★（Codex review443 の1）",
        "file": "scripts/release_verdict.py",
        "before": "    _pg = (f\"機種ページはこの晩取れず、前に見たときは {page_month} まで（日付なし）\" if page_unread and page_month\n",
        "after": "    _pg = (f\"機種ページはこの晩取れず、前に見たときは {page_month} まで（日付なし）\" if False\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：年月までの機種ページで、2AIが確かめたカレンダーの日付を使わない★（Codex review444 の1）",
        "file": "scripts/dmm_machine.py",
        "before": "                if _mv == \"CONFIRM\":\n",
        "after": "                if False:\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：年月までの機種ページでカレンダーの日付を使ったとき、その年月を名乗らない★（Codex review444 の1）",
        "file": "scripts/dmm_machine.py",
        "before": "                    page_overruled = rel\n                    rel, prec, from_cal = _cal_m, \"day\", True\n",
        "after": "                    rel, prec, from_cal = _cal_m, \"day\", True\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵が、使っていないカレンダーの日付で「2AIが決めます」と書く★（Codex review444 の3）",
        "file": "scripts/add_machine_health.py",
        "before": "                    if _cal_use:",
        "after": "                    if len(_cal_raw) == 10:",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：別の月の日付への CONFIRM を、判断したときの機種ページの年月を見ずに効かせる★（代役 review445）",
        "file": "scripts/release_verdict.py",
        "before": "    if dec == \"CONFIRM\" and pm and not str(day).startswith(pm) and rec.get(\"page_month\") != pm:\n",
        "after": "    if False:\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：年月までの機種ページで、2AIが延期と決めたカレンダーの日付を「未定」と扱わない★（代役 review445）",
        "file": "scripts/dmm_machine.py",
        "before": "                elif _mv == \"UNDECIDED\":\n",
        "after": "                elif False:\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：受け取ったカレンダーの日付を、年月までの機種ページの照会に渡さない★（代役 review445）",
        "file": "scripts/dmm_machine.py",
        "before": "    _CALENDAR_SEEN[mid] = d\n",
        "after": "",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：年月までの機種ページの問いで、判断したときの年月を見ない★（代役 review445）",
        "file": "scripts/add_machine_run.py",
        "before": "        if _cal_m and (_rv_m.page_day_near(_cal_m) or not _cal_m.startswith(_rd)) \\\n                and _rv_m.month_verdict(mid, _cal_m, _rd) == \"\":\n",
        "after": "        if _cal_m and (_rv_m.page_day_near(_cal_m) or not _cal_m.startswith(_rd)) \\\n                and _rv_m.verdict(mid, _cal_m) == \"\":\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：年月までの機種ページ＋範囲外で、カレンダーの日付が遠いと外す★（代役 review445）",
        "file": "scripts/add_machine_run.py",
        "before": "        _mo_hold = bool(len(_d_h) == 7 and not _pr_pd.get(\"release_from_calendar\") and _cal_h\n",
        "after": "        _mo_hold = bool(False and _cal_h\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：取れない晩、年月までの機種ページで延期と決めたカレンダーの日付を止めない★（代役 review445）",
        "file": "scripts/add_machine_run.py",
        "before": "        return _rv.month_verdict(mid, cal, pr, today=today) == \"UNDECIDED\"\n",
        "after": "        return False\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵が、別の月のカレンダーの日付への2AIの判断を見ない★（代役 review445）",
        "file": "scripts/add_machine_health.py",
        "before": "                _v_c = (_rv.month_verdict(_mid_c.group(1), _rel_a, _pr_h if len(_pr_h) == 7 else \"\",\n",
        "after": "                _v_c = (_rv.month_verdict(_mid_c.group(1), _rel_a, \"\",\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：機種ページが年月を書いていたときの CONFIRM を、「未定」に変わったあとも効かせる★（代役 review446）",
        "file": "scripts/release_verdict.py",
        "before": "    if dec == \"CONFIRM\" and not pm and rec.get(\"page_month\"):\n",
        "after": "    if False:\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵の「未定」の道が、機種ページが年月だったときの CONFIRM で🔴を出す★（代役 review446）",
        "file": "scripts/add_machine_health.py",
        "before": "                _v = _rv.month_verdict(_mid.group(1), rel, \"\", today=_td) if _mid else \"\"\n",
        "after": "                _v = _rv.verdict(_mid.group(1), rel, today=_td) if _mid else \"\"\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：遠いカレンダーの日付の判断を待つ間も、60日の打ち切りに当てる★（代役 review446）",
        "file": "scripts/add_machine_run.py",
        "before": "        if _cal_m and _rv_m.month_verdict(mid, _cal_m, _rd) == \"\":\n            work.pop(\"release_checked\", None)\n",
        "after": "",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：年月までの機種ページで別の月のカレンダーの日付を聞いた晩に、答えを待たず年月で記事を作る★（代役 review446）",
        "file": "scripts/add_machine_run.py",
        "before": "        if _cal_ask and not _cal_ask.startswith(str(_pr_pd.get(\"release_date\") or \"\")):\n",
        "after": "        if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵が、使わないカレンダーの日付を待ち行列の導入日から拾い直す★（代役 review446）",
        "file": "scripts/add_machine_health.py",
        "before": "        _rel_a = (_cal_raw if _cal_use else ((_pr_h if len(_pr_h) == 7 else rel[:7]) if _cal_raw and rel == _cal_raw else rel)) \\\n",
        "after": "        _rel_a = (_cal_raw if _cal_use else (rel)) \\\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：年月までの機種ページで、別の月の遠いカレンダーの日付を聞かない★（代役 review447）",
        "file": "scripts/add_machine_run.py",
        "before": "        if _cal_m and (_rv_m.page_day_near(_cal_m) or not _cal_m.startswith(_rd)) \\\n",
        "after": "        if _cal_m and (_rv_m.page_day_near(_cal_m)) \\\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：延期と記録した日付の道で、効かない CONFIRM を判断済みとして聞き直さない★（代役 review447）",
        "file": "scripts/add_machine_run.py",
        "before": "        if cal and cal != page_day and _rv.month_verdict(mid, cal, \"\") == \"\":\n",
        "after": "        if cal and cal != page_day and _rv.verdict(mid, cal) == \"\":\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：延期で範囲より先へずれた日付を永久に外す★（代役 review447）",
        "file": "scripts/add_machine_run.py",
        "before": "        _future_h = bool(_d_h) and not _pr_pd.get(\"release_from_calendar\") and _d_h[:7] > _pend._today()[:7]\n",
        "after": "        _future_h = False\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵の延期と記録した日付の道が、効かない CONFIRM で🔴を出す★（代役 review447）",
        "file": "scripts/add_machine_health.py",
        "before": "                _vc = _rv.month_verdict(_mid_c.group(1), _cd, \"\", today=_td_pd)   # ★効いている判断で見る（代役 review447）★\n",
        "after": "                _vc = _rv.verdict(_mid_c.group(1), _cd, today=_td_pd)\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵が、月替わりで先月のカレンダーの日付を古いとみなす★（代役 review447）",
        "file": "scripts/pending_machines.py",
        "before": "        return 0 <= (date.fromisoformat(month_end(d)) - sn).days <= 1\n",
        "after": "        return False\n",
        "run": ["scripts/pending_machines.py", "scripts/add_machine_health.py", "scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵が、判断待ち・保留が続く遠い新台に「続けて止まる」の🟡を出す★（代役 review447）",
        "file": "scripts/add_machine_health.py",
        "before": "                     \"RELEASE_HOLD\", \"RELEASE_TBD\")\n",
        "after": "                     )\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：番兵が、機種ページを読めていない行の古いカレンダーの日付を使う★（代役 review447）",
        "file": "scripts/add_machine_health.py",
        "before": "        _rel_a = (_cal_raw if _cal_use else ((_pr_h if len(_pr_h) == 7 else rel[:7]) if _cal_raw and rel == _cal_raw else rel)) \\\n",
        "after": "        _rel_a = (_cal_raw if _cal_use else ((_pr_h if len(_pr_h) == 7 else rel) if _cal_raw and rel == _cal_raw else rel)) \\\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：夜のカレンダーの日付の新しさを、番兵と別の決まりで見る（月替わりで捨てる）★（代役 review448）",
        "file": "scripts/add_machine_run.py",
        "before": "    if not _pend.calendar_fresh(day, seen, today or _pend._today(), CALENDAR_FRESH_DAYS):\n",
        "after": "    if not 0 <= (__import__(\"datetime\").date.fromisoformat(today or _pend._today()) - __import__(\"datetime\").date.fromisoformat(seen)).days <= CALENDAR_FRESH_DAYS:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：2AIの答え待ちを、遠いあいだ「続けて止まる」で知らせない★（代役 review448）",
        "file": "scripts/add_machine_health.py",
        "before": "                     \"RELEASE_HOLD\", \"RELEASE_TBD\")\n",
        "after": "                     \"RELEASE_HOLD\", \"RELEASE_TBD\", \"RELEASE_ASK_2AI\")\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：月替わりの延長を、翌月より後まで効かせる★（代役 review449）",
        "file": "scripts/pending_machines.py",
        "before": "    if str(today)[:7] == _next and s_ == d and sn <= t:\n",
        "after": "    if d < str(today)[:7] and s_ == d and sn <= t:\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：2AIが決めた日付にも毎晩問い直す★（2026-12-21）",
        "file": "scripts/add_machine_run.py",
        "before": "    if not _rv.page_day_near(day, today) or _rv.verdict(mid, day, today=today) != \"\":\n",
        "after": "    if not _rv.page_day_near(day, today):\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★機種ページの日付の2AIの判断：夜の処理が問いを出す部品を呼ばない★（2026-12-21）",
        "file": "scripts/add_machine_run.py",
        "before": "        _asked = \"page\" if _ask_page_day(work, mid, got, runs=runs) else \"\"\n",
        "after": "        _asked = \"\"\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★導入日の2AIの判断：壊れた記録でも使う★",
        "file": "scripts/release_verdict.py",
        "before": "    if not isinstance(rec, dict) or problems({k: rec.get(k) for k in (\"machine_id\", \"day\", \"decision\", \"by\", \"why\", \"page_month\")\n",
        "after": "    if not isinstance(rec, dict) or False and problems({k: rec.get(k) for k in (\"machine_id\", \"day\", \"decision\", \"by\", \"why\", \"page_month\")\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★DMMの機種ページ：2AIの判断を見ずにカレンダーの日付を受け取る★",
        "file": "scripts/dmm_machine.py",
        "before": "    if not _rv.calendar_ok(mid, d):\n        return False\n",
        "after": "    if False:\n        return False\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★夜の新台：カレンダーと機種ページの食い違いを2AIへ問わない★",
        "file": "scripts/add_machine_run.py",
        "before": "            _log(f\"  ★2AIに聞くこと（待ち行列）: {_rv.question_text(str(work.get('name') or ''), mid, cal)}\")\n",
        "after": "            pass\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★夜の新台：2AIが「未定」と決めた日付でも毎晩問い直す★",
        "file": "scripts/add_machine_run.py",
        "before": "        if _rv.verdict(mid, cal) == \"UNDECIDED\":\n",
        "after": "        if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★見張り番：2AIの判断を見ず、カレンダーの日付だけで🔴を出す★",
        "file": "scripts/add_machine_health.py",
        "before": "                if _v == \"CONFIRM\":\n",
        "after": "                if _v != \"UNDECIDED\":\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★見張り番：判断待ちの食い違いを🟡で見せない★",
        "file": "scripts/add_machine_health.py",
        "before": "                elif _v != \"UNDECIDED\":\n",
        "after": "                elif False:\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★育成：見送りの前の導入日確認で、2AIの判断が無いカレンダーの日付を使う★",
        "file": "scripts/grow_machine.py",
        "before": "        return _cal_r if _cal_r and _rv_r.calendar_ok(m.group(1), _cal_r) else RELEASE_UNCONFIRMED",
        "after": "        return _cal_r or RELEASE_UNCONFIRMED",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：判断の無いカレンダーの日付を、問いへ候補として渡さない★",
        "file": "scripts/grow_machine.py",
        "before": "    if cal and mid:\n        return dict(vo, calendar_candidate={\"machine_id\": mid, \"day\": cal})\n",
        "after": "    if False:\n        return dict(vo, calendar_candidate={\"machine_id\": mid, \"day\": cal})\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：カレンダーの日付が正しいかを2AIへ問わず、今までの問いだけ出す★",
        "file": "scripts/grow_machine.py",
        "before": "    if _c.get(\"machine_id\") and _c.get(\"day\"):\n",
        "after": "    if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★見張り番：機種ページの「未定」の印（page_undecided）を見ず、release_tbd だけで分ける★",
        "file": "scripts/add_machine_health.py",
        "before": "        _page_tbd = bool(it.get(\"page_undecided\") or (it.get(\"release_tbd\") and not it.get(\"page_release\")))\n",
        "after": "        _page_tbd = bool(it.get(\"release_tbd\") and not it.get(\"page_release\"))\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★見張り番：未定の機種の導入日を、カレンダー専用の欄ではなく待ち行列の導入日から読む★",
        "file": "scripts/add_machine_health.py",
        "before": "            rel = str(it.get(\"calendar_day\") or \"\")\n",
        "after": "            rel = str(rel or \"\")\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★発見：機種ページが取れた晩の「未定」の印を待ち行列へ書かない★",
        "file": "scripts/dmm_discover.py",
        "before": "            _pend.note_page_release(_it_q, got.get(\"page_undecided\", False))\n",
        "after": "            pass\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★発見：機種ページそのものが「未定」と書いていても印を付けない★",
        "file": "scripts/dmm_discover.py",
        "before": "[0]):\n            out[\"page_undecided\"] = True\n",
        "after": "[0]) and False:\n            out[\"page_undecided\"] = True\n",
        "run": ["scripts/dmm_discover.py", "scripts/pending_machines.py"],
    },
    {
        "why": "★記事づくり：2AIが正しいと決めたカレンダーの日付で読めたときも「未定」の印を外す★",
        "file": "scripts/add_machine_run.py",
        "before": "    _pend.note_page_release(work, bool(got.get(\"release_from_calendar\")) and not _overruled)\n",
        "after": "    _pend.note_page_release(work, False)\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★記事づくり：機種ページが「未定」のとき、番兵が見る印を付けない★",
        "file": "scripts/add_machine_run.py",
        "before": "    _pend.note_page_release(work, True)   # ★番兵が見る印（機種ページそのものが「未定」）★\n",
        "after": "    pass\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★DMMの機種ページ：断ったときも前に受け取ったカレンダーの日付を残す★",
        "file": "scripts/dmm_machine.py",
        "before": "    _CALENDAR_DAYS.pop(mid, None)\n",
        "after": "    pass\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★DMMの機種ページ：受け取ったあとで2AIの判断が変わっても、残っている日付で読む★",
        "file": "scripts/dmm_machine.py",
        "before": "                    if not _rv_p.calendar_ok(said or str(want_id), cal):\n",
        "after": "                    if False:\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★導入日の2AIの判断：判断者が1つの文字列でも受け取る（保存で1字ずつに割れる）★",
        "file": "scripts/release_verdict.py",
        "before": "    if not (isinstance(_by, list) and len(_by) == 2 and all(isinstance(x, str) for x in _by)) \\\n",
        "after": "    if False \\\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★育成：2AIが「未定」と決めた日付でも「カレンダーでも見つかりません」と問う★",
        "file": "scripts/grow_machine.py",
        "before": "        if _rvq.verdict(_c[\"machine_id\"], _c[\"day\"]) != \"UNDECIDED\":\n",
        "after": "        if True:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★待ち行列：印を作る前からある「未定」の行のうち、最後の理由が未定の行に印を付けない★",
        "file": "scripts/pending_machines.py",
        "before": "        if it.get(\"release_tbd\") or _dmg.RELEASE_UNDECIDED_MARK in str(it.get(\"last_reason\") or \"\"):\n",
        "after": "        if it.get(\"release_tbd\"):\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：新しい番号へ移すとき「未定」の印を外す（古い番号の導入日で🔴）★",
        "file": "scripts/pending_machines.py",
        "before": "    it[\"identity_url\"] = str(url)\n    it[\"source_machine_id\"] = str(machine_id)\n    it[\"state\"] = READY\n",
        "after": "    it.pop(\"page_undecided\", None)\n    it[\"identity_url\"] = str(url)\n    it[\"source_machine_id\"] = str(machine_id)\n    it[\"state\"] = READY\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★記事づくり：カレンダーの候補が空の晩に、前に受け取った日付を消さない★",
        "file": "scripts/add_machine_run.py",
        "before": "    if _dm.use_calendar_day(mid, _cal):\n",
        "after": "    if _cal and _dm.use_calendar_day(mid, _cal):\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★発見：機種ページとカレンダーの日付が食い違った晩、待ち行列の導入日をカレンダーの古い日付のままにする★",
        "file": "scripts/dmm_discover.py",
        "before": "                    _pend.set_page_release_date(_it_h, got[\"page_release\"])\n",
        "after": "                    pass\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：機種ページで確かめた日付が月までのとき、古い日まで（release_day）を残す★",
        "file": "scripts/pending_machines.py",
        "before": "    else:\n        item.pop(\"release_day\", None)\n    item[\"release_seen\"] = _today()\n",
        "after": "    item[\"release_seen\"] = _today()\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★育成：見送りの前の導入日確認で、前に受け取ったカレンダーの日付を消さずに読む★",
        "file": "scripts/grow_machine.py",
        "before": "        _dmr.use_calendar_day(m.group(1), \"\")     # ★前に受け取ったカレンダーの日付を消してから読む★（Codex review422）\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★見張り番：機種ページで確かめた日付ではなく、発見が書き直したカレンダーの日付で🔴を決める★",
        "file": "scripts/add_machine_health.py",
        "before": "        rel = _pend.alert_release(it)\n",
        "after": "        rel = _pend.release_of(it)\n",
        "run": ["scripts/add_machine_health.py", "scripts/pending_machines.py", "scripts/dmm_discover.py"],
    },
    {
        "why": "★待ち行列：食い違った晩に機種ページの日付を専用の欄へ残さない（翌晩に取れないと古い日付へ戻る）★",
        "file": "scripts/pending_machines.py",
        "before": "    item[\"release_seen\"] = _today()\n    note_page_date(item, r)\n",
        "after": "    item[\"release_seen\"] = _today()\n",
        "run": ["scripts/add_machine_health.py", "scripts/pending_machines.py", "scripts/dmm_discover.py"],
    },
    {
        "why": "★待ち行列：機種ページが「未定」になっても、前に確かめた日付を使い続ける★",
        "file": "scripts/pending_machines.py",
        "before": "        item.pop(\"page_release\", None)     # ★機種ページが「未定」になった＝前に確かめた日付はもう使わない★\n",
        "after": "",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：機種ページの日付があれば、同じ月の日まででも待ち行列の日を使わない★",
        "file": "scripts/pending_machines.py",
        "before": "        if len(c) == 10 and c.startswith(pr):\n            return c\n",
        "after": "        if False:\n            return c\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★記事づくり：機種ページで確かめた日付を残さない★",
        "file": "scripts/add_machine_run.py",
        "before": "        _pend.note_page_date(work, got.get(\"release_date\") or \"\")   # ★機種ページで確かめた日付を残す（Codex review423）★\n",
        "after": "        pass\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★育成：導入カレンダーの日付への2AIの判断を、計画の指紋に入れない★",
        "file": "scripts/grow_machine.py",
        "before": "MACHINES, SITEMAP, _cv.STORE, _rv_fp.STORE)}}",
        "after": "MACHINES, SITEMAP, _cv.STORE)}}",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★待ち行列：機種ページが月までのとき、カレンダーの日を見ずに月の1日として番兵に読ませる★",
        "file": "scripts/pending_machines.py",
        "before": "    for c in (rel, str(item.get(\"calendar_day\") or \"\").strip()):\n",
        "after": "    for c in (rel,):\n",
        "run": ["scripts/add_machine_health.py", "scripts/pending_machines.py", "scripts/dmm_discover.py"],
    },
    {
        "why": "★育成：導入日だけを細かくする経路で、計画のあとの2AIの判断の変化を見ない★",
        "file": "scripts/grow_machine.py",
        "before": "            if not verdict_unchanged(got):\n",
        "after": "            if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：判断の控えの指紋が計画に無くても「変わっていない」と言う★",
        "file": "scripts/grow_machine.py",
        "before": "    if _rv_u.STORE not in fp:\n        return False\n",
        "after": "    if _rv_u.STORE not in fp:\n        return True\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★発見：名前が合わないページでも、機種ページの日付・「未定」の印を持ち帰る★",
        "file": "scripts/dmm_discover.py",
        "before": "    ok, why = _dm.name_matches(got[\"heading\"], row[\"name\"])\n    if not ok:\n",
        "after": "    out[\"page_undecided\"] = bool(got.get(\"release_from_calendar\"))\n    ok, why = _dm.name_matches(got[\"heading\"], row[\"name\"])\n    if not ok:\n",
        "run": ["scripts/dmm_discover.py"],
    },
    {
        "why": "★見張り番：導入日の根拠がカレンダーだけの行を、2AIの判断を見ずに🔴にする★",
        "file": "scripts/add_machine_health.py",
        "before": "            if _cal_only:\n                _v_c = ",
        "after": "            if False:\n                _v_c = ",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★見張り番：カレンダーだけの行で、2AIが「未定」と決めていても🔴にする★",
        "file": "scripts/add_machine_health.py",
        "before": "                if _v_c == \"UNDECIDED\":\n                    continue\n",
        "after": "",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★発見：別の機種の名前のページの「未定」でも印を付ける★",
        "file": "scripts/dmm_discover.py",
        "before": "                and _dm.name_matches(str(getattr(e, \"heading\", \"\") or \"\"), row[\"name\"])[0]):\n            out[\"page_undecided\"] = True\n",
        "after": "                and True):\n            out[\"page_undecided\"] = True\n",
        "run": ["scripts/dmm_discover.py"],
    },
    {
        "why": "★記事づくり：別の機種の名前のページの「未定」でも、機種ページの印を付ける★",
        "file": "scripts/add_machine_run.py",
        "before": "            if not _ok_u:\n                work[\"_name_conflict\"]",
        "after": "            if False:\n                work[\"_name_conflict\"]",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★記事づくり：名前の照合より前に、機種ページの日付と印を書く★",
        "file": "scripts/add_machine_run.py",
        "before": "    work.pop(\"release_tbd\", None)\n    work[\"release_checked\"] = _pend._today()\n",
        "after": "    work.pop(\"release_tbd\", None)\n    work[\"release_checked\"] = _pend._today()\n    _pend.note_page_release(work, bool(got.get(\"release_from_calendar\")))\n    if not got.get(\"release_from_calendar\"):\n        _pend.note_page_date(work, got.get(\"release_date\") or \"\")\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★DMMの機種ページ：「未定」の例外に見出しを持たせない★",
        "file": "scripts/dmm_machine.py",
        "before": "                    _e_u.heading = _machine_name(html, _w.page_title(html) or \"\")\n",
        "after": "",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★見張り番：機種ページで確かめていない行で、使う導入日がカレンダーの日と同じときだけ2AIの判断を見る（移し替え・まとめで🔴が戻る）★",
        "file": "scripts/add_machine_health.py",
        "before": "        _cal_only = bool(_mid_c) and len(_pr_h) < 10\n",
        "after": "        _cal_only = bool(_mid_c) and len(_pr_h) < 10 and rel == str(it.get(\"calendar_day\") or \"\")\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★導入日の2AIの判断：取れなかった晩の問いにも「機種ページは未定」と書く★",
        "file": "scripts/release_verdict.py",
        "before": "           else \"機種ページはこの晩取れず確かめられていません\" if page_unread\n",
        "after": "           else \"機種ページは「未定」\" if page_unread\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★見張り番：確かめていない行で、3日前の判定を使う導入日、判断の照会をカレンダーの日で別々に見る（別の日への CONFIRM で🔴）★",
        "file": "scripts/add_machine_health.py",
        "before": "        _rel_a = (_cal_raw if _cal_use else ((_pr_h if len(_pr_h) == 7 else rel[:7]) if _cal_raw and rel == _cal_raw else rel)) \\\n            if _cal_only else rel\n",
        "after": "        _rel_a = rel\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★通信の名簿：用途ごとの道筋（purpose_paths）を見ず、画像の置き場を記事を読む用途にも開ける★",
        "file": "scripts/automation_policy.py",
        "before": "    prefixes = pp.get(purpose) or conf[\"path_prefixes\"]",
        "after": "    prefixes = conf[\"path_prefixes\"] + [x for v in pp.values() for x in v]",
        "run": ["scripts/automation_policy.py"],
    },
    {
        "why": "★通信の名簿：purpose_paths の用途が purpose に無くても読む★",
        "file": "scripts/automation_policy.py",
        "before": "        if k not in (c.get(\"purpose\") or []):",
        "after": "        if False:",
        "run": ["scripts/automation_policy.py"],
    },
    {
        "why": "★直しの記録：--stuck-days を無視していつも14日で数える（朝の担当が昨日止まった記録を拾えない）★",
        "file": "scripts/repair_journal.py",
        "before": "            got = stuck(days=max(0, a.stuck_days))",
        "after": "            got = stuck()",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★ランキング点検：持ち越しがある日の初回に、今日すでに試した件の数を差し引かない（1日の件数を超える）★",
        "file": "scripts/ranking_queue.py",
        "before": "    return got[:max(0, n - done_today)], {\"date\": today, \"keys\": [_key(it[0], it[1]) for it in got]}",
        "after": "    return got, {\"date\": today, \"keys\": [_key(it[0], it[1]) for it in got]}",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★モード一覧：前の日の割り当てで手を付けられなかった機種を、今日に引き継がない★",
        "file": "scripts/mode_queue.py",
        "before": "    got = (carry + fill)[:max(0, n)]",
        "after": "    got = pick(n, machines, decided, tried, today)",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モード一覧：引き継いだ見直しを1日の見直し枠に数えない（まだやっていない機種が外れる）★",
        "file": "scripts/mode_queue.py",
        "before": "    room = max(0, RECHECK_PER_DAY - sum(1 for s in carry if s in done))",
        "after": "    room = RECHECK_PER_DAY",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★R18：スマホの幅のはみ出しを check_one から呼ばない（誰も見ない）★",
        "file": "scripts/audit_render.py",
        "before": "    ngs += check_phone_width(page)\n",
        "after": "    pass\n",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★R18：ページの横幅が画面より広くても NG にしない★",
        "file": "scripts/audit_render.py",
        "before": "    if got[\"sw\"] > got[\"W\"] + 1:",
        "after": "    if False:",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★画面写し：縦に長いページを分けずに1枚にする（細かい崩れが読めない）★",
        "file": "scripts/phone_shot.py",
        "before": "        h = min(SLICE_H, total_h - y)",
        "after": "        h = total_h",
        "run": ["scripts/phone_shot.py"],
    },
    {
        "why": "★画面写し：404・500のページでも撮れたことにする★",
        "file": "scripts/phone_shot.py",
        "before": "    if not 200 <= status < 300:",
        "after": "    if False:",
        "run": ["scripts/phone_shot.py"],
    },
    {
        "why": "★画面写し：記事ページの見出しが別の機種でも撮れたことにする★",
        "file": "scripts/phone_shot.py",
        "before": "        return _squash(h1) == n",
        "after": "        return True",
        "run": ["scripts/phone_shot.py"],
    },
    {
        "why": "★画面写し：ポチポチくんの題を見ずに撮れたことにする★",
        "file": "scripts/phone_shot.py",
        "before": "        return _squash(title).startswith(n + _squash(\"小役カウンター\"))",
        "after": "        return True",
        "run": ["scripts/phone_shot.py"],
    },
    {
        "why": "★画面写し：待つ間に別のページへ移っても確かめ直さない★",
        "file": "scripts/phone_shot.py",
        "before": "        page.wait_for_timeout(800)\n        # ★待ったあとに、いまいるページをもう一度確かめる★（Codexの2回目＝待つ間に別のページへ移ると通っていた）\n        why = response_problem(200, url, page.url)\n",
        "after": "        page.wait_for_timeout(800)\n        # ★待ったあとに、いまいるページをもう一度確かめる★（Codexの2回目＝待つ間に別のページへ移ると通っていた）\n        why = \"\"\n",
        "run": ["scripts/phone_shot.py"],
    },
    {
        "why": "★画面写し：撮っている間に別のページへ移っても成功にする★",
        "file": "scripts/phone_shot.py",
        "before": "            raise RuntimeError(why + \"（撮っている間に移りました・この回の写しは使わない）\")",
        "after": "            pass",
        "run": ["scripts/phone_shot.py"],
    },
    {
        "why": "★画面写し：撮り切れなかった末尾を失敗に数えない★",
        "file": "scripts/phone_shot.py",
        "before": "            _log(f\"撮り切れない {slug} {kind}: 末尾{cut}px\")\n            return 1\n",
        "after": "            _log(f\"撮り切れない {slug} {kind}: 末尾{cut}px\")\n            return 0\n",
        "run": ["scripts/phone_shot.py"],
    },
    {
        "why": "★点検表：あとから足した項目を、前に済ませた担当にも求める（全部の担当が未完了に戻る）★",
        "file": "scripts/machine_turn.py",
        "before": "            and not (k in ITEM_SINCE and started < ITEM_SINCE[k])]",
        "after": "            and True]",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★止めた欄：続けて止まった回数を数えない（何回止まっても毎朝先頭）★",
        "file": "scripts/checker_verdict.py",
        "before": '                                     if str(cur.get("result") or "") == "ERROR" else 1)',
        "after": "                                     if False else 1)",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★取り直しに失敗しても止めずに記事を作る"
               "（作ってから止めると、次の工程が拾える形で残る）★",
        "file": "scripts/grow_machine.py",
        "before": ('            if _rv.get("invalid"):\n'
                   '                out["problems"] += [\n'
                   '                    f"控えを確かめ直せません: {x}"\n'
                   '                    for x in (_rv.get("invalid") or [])]\n'
                   '                return out'),
        "after": ('            if _rv.get("invalid"):\n'
                  '                out["problems"] += [\n'
                  '                    f"控えを確かめ直せません: {x}"\n'
                  '                    for x in (_rv.get("invalid") or [])]'),
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★ひな型のずれを見つけられなくする"
               "（ひな型を直した日に、既存の記事が永久に古いまま残る）★",
        "file": "scripts/grow_machine.py",
        "before": '        return ["書き出しの言い回しが、いまのひな型と違います"]',
        "after": "        return []",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★ずれていても様子見で飛ばす"
               "（出典が変わらない機種は二度と追いつかない）★",
        "file": "scripts/grow_machine.py",
        "before": ("                if (_pr.get(\"skip\") "
                   "and not template_drift(cur, _od0)\n"
                   "                        and not confirmed_drift(slug) and not _rd and not _td):"),
        "after": ("                if (_pr.get(\"skip\")\n"
                  "                        and not confirmed_drift(slug) and not _rd and not _td):"),
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★ずれていても「育てるものがありません」で止める★"
               "（記事を作るところまで来ても書かない）",
        "file": "scripts/grow_machine.py",
        "before": "    if nn and template_drift(machine, old_detail):\n"
                  "        return []",
        "after": "    if False:\n        return []",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★記事データの危険なHTMLを素通りさせる"
               "（JS側は innerHTML に入れるので読者のブラウザで動く）★",
        "file": "scripts/publish_new_machine.py",
        "before": "    ng += _unsafe_places(detail)",
        "after": "    ng += []",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★HTMLの安全判定を読めないときに素通りさせる"
               "（守りが黙って消える）★",
        "file": "scripts/publish_new_machine.py",
        "before": ('        return [f"HTMLの安全判定を読めません:'
                   ' {type(e).__name__}: {e}"]'),
        "after": "        return []",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★CIと本番でPythonの版がずれても素通りさせる"
               "（Unicodeの表が違い、事前CIが緑でも本番だけ落ちる）★",
        "file": "scripts/pre_push_check.py",
        "before": '    if len(set(vals)) != 1:',
        "after": "    if False:",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★summaryBoxes の契約を描画側と食い違わせる"
               "（描画側が読む label/value を拒否し、"
               "読まない title/body を通していた）★",
        "file": "scripts/publish_new_machine.py",
        "before": ('                if not isinstance(b, dict)'
                   ' or set(b) - {"label", "value", "role"}:'),
        "after": ('                if not isinstance(b, dict)'
                  ' or set(b) - {"title", "body", "type"}:'),
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★settei の空の表で見出し検査を飛ばす"
               "（JSは行が空でも headers.map を呼ぶのでページごと落ちる）★",
        "file": "scripts/publish_new_machine.py",
        "before": ('                  and (sec.get("type") == "settei"'
                   ' or (tb.get("rows") or []))'),
        "after": '                  and (tb.get("rows") or [])',
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★表の小見出し・セルが読者に見えなくても通す"
               "（<br> だけの小見出しや値の欄が空のまま出る）★",
        "file": "scripts/publish_new_machine.py",
        "before": ('                elif k in tb and tb[k] != ""'
                   ' and not _visible(tb[k], sec):'),
        "after": "                elif False:",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★足すだけの決まりを「今日無人が動いたか」で効かせる"
               "（更新タスクは毎朝動くので事実上いつも効き、"
               "対話セッションが壊し方を1行消すだけで押し出しが止まる＝"
               "守りが移れば壊し方も移すしかないので出口が無い）★",
        "file": "scripts/pre_push_check.py",
        "before": "    _ao = append_only_problem(changed, "
                  "unattended=_lock_is_live())",
        "after": "    _ao = append_only_problem(changed, unattended=True)",
        "run": ["scripts/pre_push_check.py"],
    },
    # ─── 2026-09-21・「点検済み」の日付を機械で止める（運営者の指示）───
    {
        "why": "★Codexを待っている件があっても「点検済み」を押す"
               "（★その機種が直近10日ぶん順番から外れる＝"
               "拾おうとした台が忘れられる★）★",
        "file": "scripts/mark_reviewed.py",
        "before": "        if state in WAITING_2AI:",
        "after": "        if False:",
        "run": ["scripts/mark_reviewed.py"],
    },
    {
        "why": "★直しの記録を読めないときも「無い」として押す"
               "（★記録が壊れた日に、静かに順番から外れる★）★",
        "file": "scripts/mark_reviewed.py",
        "before": "        return [f\"\u76f4\u3057\u306e\u8a18\u9332\u3092"
                  "\u8aad\u3081\u307e\u305b\u3093"
                  "\uff08{type(e).__name__}: {str(e)[:60]}\uff09\"]",
        "after": "        return []",
        "run": ["scripts/mark_reviewed.py"],
    },
    {
        "why": "★書いた後に読み直さない"
               "（★書けていなくても「点検済みにした」と言う★）★",
        "file": "scripts/mark_reviewed.py",
        "before": "    if str(got.get(slug) or \"\") != day:",
        "after": "    if False:",
        "run": ["scripts/mark_reviewed.py"],
    },
    # ─── 2026-09-25・記事の直しで残した守り（言うだけでは通さない／数字を作らない）───
    {
        "why": "★出どころの逐語がサイトに在るかを見ない（★架空の出どころを書けば、どんな数値でも書ける★）★",
        "file": "scripts/decide_now.py",
        "before": "                if not _from_conf and src not in published:\n",
        "after": "                if False:\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★足す数値が出どころの逐語に在るかを見ない（★数字を作れる★）★",
        "file": "scripts/decide_now.py",
        "before": "                missing = [n for n in added if n not in _numbers(src)]",
        "after": "                missing = []",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★数値の符号を数えない（★+500枚 を -500枚 に書き換えても、出どころを問われない★）★",
        "file": "scripts/decide_now.py",
        "before": "NUM_PATTERN = (r\"(?<![\\d.])[-−▲△+＋][ \\u3000\\t]*\\d+(?:\\.\\d+)?\"",
        "after": "NUM_PATTERN = (r\"(?!x)x\"",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★符号のあとの空白を読まない（★「- 500枚」の符号が落ちて、出どころの検査に入らない★）★",
        "file": "scripts/decide_now.py",
        "before": "NUM_PATTERN = (r\"(?<![\\d.])[-−▲△+＋][ \\u3000\\t]*\\d+(?:\\.\\d+)?\"",
        "after": "NUM_PATTERN = (r\"(?<![\\d.])[-−▲△+＋]\\d+(?:\\.\\d+)?\"",
        "run": ["scripts/decide_now.py"],
    },
    # ─── 2026-09-25・Codex185の指摘（守りの厚み）───
    {
        "why": "★同じ欄が modeData と直下にあるとき、片方だけ書く（★公開の関所が食い違いで止まる★）★",
        "file": "scripts/checker_verdict.py",
        "before": "                ck[key] = _dir",
        "after": "                pass",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★壊れた合意も取り下げられる（★壊れた事実が健康な記録に見える★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if _bw:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★取り下げた記録に2AIの両方の判断が無くても、壊れた記録として扱わない★",
        "file": "scripts/repair_journal.py",
        "before": "        if _pair(sorted(_wb)) is None:",
        "after": "        if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★取り下げた記録に理由が無くても、壊れた記録として扱わない★",
        "file": "scripts/repair_journal.py",
        "before": "        if len(str(rec.get(\"withdrawn_why\") or \"\").strip()) < MIN_WITHDRAW_WHY:",
        "after": "        if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★「押すかだけ見る」が日数の上限を見ない（★3日目以降も永久に「押さない」と答える★）★",
        "file": "scripts/mark_reviewed.py",
        "before": "    return len(_days_if_refused(st, slug, day)) > MAX_REFUSAL_DAYS, ng",
        "after": "    return False, ng",
        "run": ["scripts/mark_reviewed.py"],
    },
    # ─── 2026-09-25・Codex186の指摘 ───
    {
        "why": "★直下の欄を丸ごと置き換える（★直下にだけある注記が消える★）★",
        "file": "scripts/checker_verdict.py",
        "before": "                _dir = dict(ck[key])",
        "after": "                _dir = {}",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★もとの合意の判断者が片方だけでも取り下げる★",
        "file": "scripts/repair_journal.py",
        "before": "    if rec.get(\"state\") == \"AGREED\" and _cv.judges_pair(rec.get(\"decided_by\") or []) is None:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★取り下げた記録で、もとの合意の判断者を見ない★",
        "file": "scripts/repair_journal.py",
        "before": "        if _from == \"AGREED\" and _pair(sorted(_db)) is None:",
        "after": "        if False:",
        "run": ["scripts/repair_journal.py"],
    },
    # ─── 2026-09-27・恩恵の分からないスルー天井を採っていた（台帳#717）───
    {
        "why": "★恩恵が分からない天井も採る（★到達して何が起きるか分からない天井が読者に出る★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "        if v[\"sample\"].get(\"benefit\"):\n            continue",
        "after": "        if True:\n            continue",
        "run": ["scripts/ceiling_lookup.py"],
        "issues": [717],
    },
    {
        "why": "★落とした天井を黙って消す（★回数は読めているのに、その天井が永久に欠落する★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "        missing_benefit.append({",
        "after": "        [].append({",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★恩恵の分からない天井を2AIへの問いにしない（★誰にも届かないまま欠落する★）★",
        "file": "scripts/add_machine_run.py",
        "before": "    got.setdefault(\"read_questions\", []).extend(\n        missing_benefit_questions(unanswered_benefit_rows(",
        "after": "    [].extend(\n        missing_benefit_questions(unanswered_benefit_rows(",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★設定変更後に短くなる天井も天井の項目へ案内する（★2本目の天井ができて監査36が書き込みを毎回取り消す★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        if (str(rec.get(\"after_event\") or \"\") == \"設定変更\"\n                and str(rec.get(\"kind\") or \"\") == \"GAME\"):",
        "after": "        if (False\n                and str(rec.get(\"kind\") or \"\") == \"GAME\"):",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★設定変更後の天井の記録先を reset#ceiling 固定にする（★天井が2つある機種で、あとの答えが前の記録を上書きする★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        return \"reset#\" + (fld.split(\"#\", 1)[1] if \"#\" in fld else f\"ceiling-{mb.get('amount')}\")\n",
        "after": "        return \"reset#ceiling\"\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★候補ごとの項目名をやめて `ceiling` 固定にする（★2つ目の答えが1つ目と既存の記録を消す★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    return \"ceiling#\" + head + \"-\" + sig",
        "after": "    return \"ceiling\"",
        "run": ["scripts/ceiling_lookup.py", "scripts/add_machine_run.py"],
    },
    {
        "why": "★項目名の指紋を、候補の身元（11項目）から作らない（★モードだけ違う天井が同じ項目名になり、また上書きが起きる／英数字が残らない名前も同名になる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    sig = hashlib.sha1(_key_raw(sample).encode(\"utf-8\")).hexdigest()[:6]",
        "after": "    sig = hashlib.sha1(head.encode(\"utf-8\")).hexdigest()[:6]",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★落とした天井に身元の添え書きを付けない（★モードだけ違う2件が、2AIには同じ文面で2つ並ぶ★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "            \"ident\": ceiling_ident(s),",
        "after": "            \"ident\": {},",
        "run": ["scripts/ceiling_lookup.py", "scripts/add_machine_run.py"],
    },
    {
        "why": "★問いの文に身元を書かない（★項目名だけ分かれても、2AIはどちらの天井の話か決められない★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        ipart = f\"（{ii}）\" if ii else \"\"",
        "after": "        ipart = \"\"",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★記録する値に入れる項目を、取り込みが見る顔ぶれから作らない（★モードを省いた案内どおり記録すると、2件目が材料への取り込みで黙って捨てられる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    for k in _cv.ceiling_box_fields():\n        v = sample.get(k)\n        if v not in (None, \"\", False):\n            if k == \"count_note\":",
        "after": "    for k in (\"kind\", \"amount\", \"unit\", \"counted\"):\n        v = sample.get(k)\n        if v not in (None, \"\", False):\n            if k == \"count_note\":",
        "run": ["scripts/ceiling_lookup.py", "scripts/confirmed_values.py"],
    },
    {
        "why": "★落とした天井に『記録する値に入れる項目』を付けない（★案内が身元を並べられず、2件目が取り込みで捨てられる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "            \"record\": ceiling_record_fields(s),",
        "after": "            \"record\": {},",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★問いの案内に、値へ入れる項目を並べない（★2AIが身元を落として記録し、2件目が取り込みで捨てられる★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        rp = (\"／\".join(f\"{k}={v}\" for k, v in rec.items())\n              or \"kind・amount・unit・counted\")",
        "after": "        rp = \"kind・amount・unit・counted\"",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★落とした天井に読んだ先のURLを付けない（★2AIが確かめに行けない★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "            \"urls\": sorted(v.get(\"urls\") or []),",
        "after": "            \"urls\": [],",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★スルー天井を2AIで記録できなくする（★恩恵を確かめても、記録する口が無くなる★）★",
        "file": "scripts/confirmed_values.py",
        "before": "                \"enums\": {\"kind\": (\"GAME\", \"CYCLE\", \"POINT\", \"THROUGH\")},",
        "after": "                \"enums\": {\"kind\": (\"GAME\", \"CYCLE\", \"POINT\")},",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★スルー天井で『何をスルーしたか』を求めない（★CZとREGとボーナスを取り違える★）★",
        "file": "scripts/confirmed_values.py",
        "before": "                \"required_by_kind\": {\"THROUGH\": (\"counted\",)},",
        "after": "                \"required_by_kind\": {},",
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-09-26・当選契機の並びを天井と読んで公開した（台帳#716）───
    {
        "why": "★保証の言葉が別の『回目』に付いていても、スルー天井として採る（★当選契機の並びを天井として公開する★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    r\"(?:は天井|(?:(?!\\d\\s*回目)[^。]){0,14}?(?:必ず|確定|濃厚))\")",
        "after": "    r\"(?:は天井|[^。]{0,14}?(?:必ず|確定|濃厚))\")",
        "run": ["scripts/ceiling_lookup.py"],
        "issues": [717],
    },
    # ─── 2026-09-26・Codex190の指摘（天井は2AIが勝つ／目安も天井を見る）───
    {
        "why": "★持ち越すとき、材料の天井で2AIの天井を上書きする（★別の欄の天井が入り、線が浅いので検査も素通りする★）★",
        "file": "scripts/grow_machine.py",
        "before": "            conf[\"ceiling\"] = whole[k][\"ceiling\"]",
        "after": "            conf.setdefault(\"ceiling\", whole[k][\"ceiling\"])",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★天井が食い違っても2AIへ問いを出さない（★黙って片方を採り、誰も気づかない★）★",
        "file": "scripts/grow_machine.py",
        "before": "            if conf.get(\"ceiling\") not in (None, whole[k][\"ceiling\"]):",
        "after": "            if False:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★完成形の検査で、読者に出る目安（target）を見ない（★目安が天井を超えても通る★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        for lv in LEVELS + (\"target\",):",
        "after": "        for lv in LEVELS:",
        "run": ["scripts/grow_machine.py", "scripts/checker_verdict.py"],
    },
    # ─── 2026-09-26・育てると2AIの狙い目の線が消える（台帳#716）───
    {
        "why": "★育てるとき、2AIが決めた狙い目の線を持ち越さない（★毎朝の育成で線が静かに消える★）★",
        "file": "scripts/grow_machine.py",
        "before": "    out[\"problems\"] += carry_checker(cur, machine, out[\"questions\"])",
        "after": "    pass",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★持ち越しが、線のある欄を見つけても何もしない（★呼んでいるのに消える★）★",
        "file": "scripts/grow_machine.py",
        "before": "        if got:\n            lines[k], whole[k] = got, conf",
        "after": "        if False:\n            lines[k], whole[k] = got, conf",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★材料から早見表を作れなかった晩に、2AIの線を捨てる★",
        "file": "scripts/grow_machine.py",
        "before": "        nck = {\"unit\": str(ock.get(\"unit\") or \"G\"), \"modes\": []}",
        "after": "        return ng",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★2AIが足した欄を丸ごと持ち越さない（★天井ごと消える★）★",
        "file": "scripts/grow_machine.py",
        "before": "            nck[k] = dict(whole[k])",
        "after": "            nck[k] = {}",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★線が材料の天井より深くても、書かずに止めない（★天井より深い狙い目が読者の道具に入る★）★",
        "file": "scripts/grow_machine.py",
        "before": "    for p in _ckv_cc.merged_problems(new):",
        "after": "    for p in []:",
        "run": ["scripts/grow_machine.py"],
    },
    # ─── 2026-09-25・Codex188の指摘（2か所の欄が既に食い違っているとき）───
    {
        "why": "★直下と modeData の同じ欄が既に食い違っていても書く（★黙って片方を採り、もう片方の値が消える★）★",
        "file": "scripts/checker_verdict.py",
        "before": "            if _clash:",
        "after": "            if False:",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★この決定で書く欄の食い違いまで断る（★線を直すだけで書けなくなる★）★",
        "file": "scripts/checker_verdict.py",
        "before": "                            if k not in _writes and (\n",
        "after": "                            if (\n",
        "run": ["scripts/checker_verdict.py"],
    },
    # ─── 2026-09-25・Codex187の指摘（範囲の区切りと記号の単位）───
    {
        "why": "★2か所の欄のうち modeData だけ直下とそろえない（★公開の関所が「同名の欄の食い違い」で止まる★）★",
        "file": "scripts/checker_verdict.py",
        "before": "                _md[key] = dict(_dir)",
        "after": "                pass",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": '★空白をはさんだ範囲の「-」を符号として読む（★「100 - 200G」が負の数に見える★）★',
        "file": 'scripts/decide_now.py',
        "before": '            if tok[0] in "-−" and tok[1:2] in (" ", "\\u3000", "\\t") \\',
        "after": '            if False and tok[0] in "-−" and tok[1:2] in (" ", "\\u3000", "\\t") \\',
        "run": ['scripts/decide_now.py'],
    },
    {
        "why": '★▲・△・+ も範囲の区切りとして落とす（★「設定1 ▲ 500枚」の符号が消える★）★',
        "file": 'scripts/decide_now.py',
        "before": '            if tok[0] in "-−" and tok[1:2] in (" ", "\\u3000", "\\t") \\',
        "after": '            if tok[0] in _SIGNS and tok[1:2] in (" ", "\\u3000", "\\t") \\',
        "run": ['scripts/decide_now.py'],
    },
    {
        "why": '★符号の直後に数字が続いても範囲として落とす（★「設定1 -500枚」の符号が消える★）★',
        "file": 'scripts/decide_now.py',
        "before": '            if tok[0] in "-−" and tok[1:2] in (" ", "\\u3000", "\\t") \\',
        "after": '            if tok[0] in "-−" \\',
        "run": ['scripts/decide_now.py'],
    },
    {
        "why": '★数値の単位を数えない（★線700に対して「700枚」、70% を 70‰ に変えても通る★）★',
        "file": 'scripts/decide_now.py',
        "before": '    return [(tok, "" if (s[end:end + 1] in _TAIL_DELIMS + _NOT_UNIT',
        "after": '    return [(tok, "" if (True',
        "run": ['scripts/checker_verdict.py'],
    },
    # ─── 2026-09-25・既存の機種のカウンターの線も2AIの決定で書く ───
    {
        "why": "★一覧の文に、決定の線にも今の文にも無い数字を書ける（★数字を作れる★）★",
        "file": "scripts/checker_verdict.py",
        "before": "            made = [n + u for n, u in _dn_num.numbers_with_unit(st)",
        "after": "            made = [n + u for n, u in []",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★modeData に入っている欄を、読まれない場所へ書く（★線を直したのに画面は古いまま★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        _in_md = _md is not None and isinstance(_md.get(key), dict)",
        "after": "        _in_md = False",
        "run": ["scripts/checker_verdict.py"],
    },
    # ─── 2026-09-25・居座った合意の取り下げ／見出しつきの行の置き換え ───
    {
        "why": "★合意の取り下げで、判断者が2AIそろっているかを見ない（★1AIだけで合意を終わらせられる★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if _cv.judges_pair(sorted(who)) is None:\n        raise JournalError(\n            \"取り下げには",
        "after": "    if not who:\n        raise JournalError(\n            \"取り下げには",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★合意の取り下げで、理由の長さを見ない★",
        "file": "scripts/repair_journal.py",
        "before": "    if len(why) < MIN_WITHDRAW_WHY:",
        "after": "    if not why:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★合意済みでない記録まで取り下げられる（★途中の直しを段階の外へ出せる★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if rec.get(\"state\") not in WITHDRAWABLE:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★取り下げた記録を、記事が変わっても立て直さない（★同じ誤りが再発しても二度と直せない★）★",
        "file": "scripts/repair_journal.py",
        "before": "        if got.get(\"state\") in (ESCALATED, \"DONE\", WITHDRAWN, RESOLVED):",
        "after": "        if got.get(\"state\") in (ESCALATED, \"DONE\", RESOLVED):",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★取り下げた記録を「壊れた記録」と読む（★壊れた記録が1件あると、全機種の記事の直しが止まる★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if rec.get(\"state\") not in STATES:",
        "after": "    if rec.get(\"state\") not in FLOW and rec.get(\"state\") != ESCALATED:",
        "run": ["scripts/repair_journal.py"],
    },
    # ─── 2026-09-25・機種一覧の並べ替えだけのコミットは照合を求めない ───
    {
        "why": "★並べ替えの判定で、同じキーが2回ある形を読めてしまう（★後勝ちで中身を差し替えても並べ替えに見える★）★",
        "file": "scripts/pre_push_check.py",
        "before": "        return json.loads(text, object_pairs_hook=_sj._no_duplicate_keys,",
        "after": "        return json.loads(text,",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★並べ替えの判定を「重なりを数えない」比べ方にする（★1件を2つに増やして別の1件を消す形が通る★）★",
        "file": "scripts/pre_push_check.py",
        "before": "    return sorted(map(_key, a)) == sorted(map(_key, b))",
        "after": "    return set(map(_key, a)) == set(map(_key, b))",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★並べ替えの判定で、一覧の形かどうかを見ない（★辞書でもキーの並びを比べて通る★）★",
        "file": "scripts/pre_push_check.py",
        "before": "    if not (isinstance(a, list) and isinstance(b, list)):",
        "after": "    if False:",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★並べ替えの免除で、機種の記事が一緒に入っていても通す（★記事の書き換えが照合なしで出る★）★",
        "file": "scripts/pre_push_check.py",
        "before": "    if arts != [_ORDER_FILE] or not sha:",
        "after": "    if not sha:",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★並べ替えの免除で、合流コミットも見る（★片方の親とだけ比べて通る★）★",
        "file": "scripts/pre_push_check.py",
        "before": "    if len(par) != 2:",
        "after": "    if not par:",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★照合の判断から、並べ替えだけの免除を外す（★夜の公開が0時をまたいだ朝は、並び順をまた押し出せない★）★",
        "file": "scripts/pre_push_check.py",
        "before": "    if order_only_commit(sha, paths, git=git):",
        "after": "    if False:",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★push前の照合が needs_check を通らず、古い判断に戻る（★判断の試験だけ緑のまま、本番の並べ替えが止まる★）★",
        "file": "scripts/pre_push_check.py",
        "before": "            if not needs_check(sha, _paths, lane):",
        "after": "            if not touches_articles(_paths):",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★触ったファイルを読むとき、名前の変更で元の置き場が消える読み方に戻す（★記事を見張りの外へ動かして並べ替えと混ぜると、照合なしで通る★）★",
        "file": "scripts/pre_push_check.py",
        "before": "    f = subprocess.run([\"git\", \"-C\", cwd or BASE, \"show\", \"--no-renames\",",
        "after": "    f = subprocess.run([\"git\", \"-C\", cwd or BASE, \"show\",",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★push前の照合が commit_paths を通らず、名前の変更を見落とす読み方に戻る★",
        "file": "scripts/pre_push_check.py",
        "before": "        _paths = commit_paths(sha)",
        "after": "        _paths = (_git(\"show\", \"--name-only\", \"--format=\", sha) or \"\").split()",
        "run": ["scripts/pre_push_check.py"],
    },
    # ─── 2026-09-23・スルー天井を判定書が知らなかった（台帳#706）───
    {
        "why": "★判定書の天井の種類から、スルー天井を外す（★採る側は採れるのに判定書が知らず、その機種の育成が毎朝例外で止まる★）★",
        "file": "scripts/page_decision.py",
        "before": "CEILING_KINDS = (\"GAME\", \"CYCLE\", \"POINT\", \"THROUGH\")",
        "after": "CEILING_KINDS = (\"GAME\", \"CYCLE\", \"POINT\")",
        "run": ["scripts/page_decision.py"],
    },
    # ─── 2026-09-23・Codex182の指摘（点検済みの日付・控えの0件）───
    {
        "why": "★壊れた記録を、機種名で絞ったあとに見る"
               "（★壊れた記録は機種名が空なので、一度も効かない★）★",
        "file": "scripts/mark_reviewed.py",
        "before": "        if state == \"BROKEN\":",
        "after": "        if False:",
        "run": ["scripts/mark_reviewed.py"],
    },
    {
        "why": "★点検済みを止める日数に上限を置かない"
               "（★終わらない記録が1件あるだけで、その機種が"
               "毎朝の枠を永久に占領する＝罠⓸★）★",
        "file": "scripts/mark_reviewed.py",
        "before": "        if len(days) <= MAX_REFUSAL_DAYS:",
        "after": "        if True:",
        "run": ["scripts/mark_reviewed.py"],
    },
    {
        "why": "★合意より後で詰まっている記録でも点検済みを止める"
               "（★Codexが要らないので止めても戻らず、枠を占領し続ける★）★",
        "file": "scripts/mark_reviewed.py",
        "before": "WAITING_2AI = (\"DETECTED\", \"CLAUDE_SEALED\", "
                  "\"CODEX_RECEIVED\")",
        "after": "WAITING_2AI = (\"DETECTED\", \"CLAUDE_SEALED\", "
                 "\"CODEX_RECEIVED\", \"AGREED\", \"APPLIED\", "
                 "\"COMMIT_VERIFIED\", \"PUSH_CONFIRMED\", \"RECHECK_PASS\")",
        "run": ["scripts/mark_reviewed.py"],
    },
    {
        "why": "★確かめてある値の控えが消えても「0件」と読む"
               "（★0件で控えた「線を引かない」が効いたまま質問が止まる★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        got = _cv_f.load(strict=False, require_exists=True)",
        "after": "        got = _cv_f.load(strict=False)",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★その機種の記録だけ壊れていても「0件」と読む"
               "（★壊れた記録が、0件で控えた判断と一致してしまう★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        return None\n    import hashlib as _hl_cf",
        "after": "        per = {}\n    import hashlib as _hl_cf",
        "run": ["scripts/checker_verdict.py"],
    },
    # ─── 2026-09-21・Codex179の指摘 ───
    {
        "why": "★免除の照合で、どのページを見たかを忘れる"
               "（★掃除の決まりごとを引けず、DMMでは免除が"
               "一度も保存できない＝実際に再現した★）★",
        "file": "scripts/page_reading.py",
        "before": "        _url = str(rec.get(\"url\") or \"\")",
        "after": "        _url = \"\"",
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★控えにページのURLを残さない"
               "（★あとから同じ姿を作り直せない★）★",
        "file": "scripts/page_reading.py",
        "before": "           \"url\": str(url or \"\"),",
        "after": "           \"_url_unused\": str(url or \"\"),",
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★「線を引かない」の照合を、項目名だけで見る"
               "（★同じ名前のまま中身が直っても永久に聞き直さない★）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if str(rec.get(\"confirmed_sha256\") or \"\") != now[0]:",
        "after": "    if sorted(rec.get(\"confirmed_fields\") or []) != now[1]:",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★確かめてある値を読めないときも、0件として扱う"
               "（★控えが消えた日に、質問が止まったまま気づけない★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        return None                        "
                  "# ★読めない・消えた★＝免除を効かせない",
        "after": "        return (\"\", [])",
        "run": ["scripts/checker_verdict.py"],
    },
    # ─── 2026-09-21・Codex178の指摘 ───
    {
        "why": "★免除の指紋を、生HTML全体で取る"
               "（★設置店が1軒増えるだけで2AIの判断が失効する★）★",
        "file": "scripts/user_area.py",
        "before": "    cut = drop_boxes(html, url, conf)",
        "after": "    cut = str(html or \"\")",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "★読む文字の指紋を免除の条件から外す"
               "（★既存の汎用タグの中へ読者の文字だけ足されても通る★）★",
        "file": "scripts/page_reading.py",
        "before": "        if _want_txt != _now.get(\"text_sha256\"):",
        "after": "        if False:",
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★文字の場所を作りの指紋から外す"
               "（★閉じ札が文字をまたいだ違いに気づけない＝"
               "その箱を落とすと材料が変わるのに同じに見える★）★",
        "file": "scripts/user_area.py",
        "before": "                self.rows.append(f\"T|{len(self.stack)}\")",
        "after": "                pass",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "★空欄の判定に、決まり文句を書き写す"
               "（★表のセルの『確認中』だけが残った機種が、"
               "育成から永久に外れる★）★",
        "file": "scripts/grow_machine.py",
        "before": "            return bool(o.strip()) and _pending_check(o)",
        "after": "            return \"\u672a\u78ba\u8a8d\uff08\" in o",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★降格で止まったとき、2AIにも台帳にも回さない"
               "（★毎日おなじ理由で止まり続け、誰も気づかない★）★",
        "file": "scripts/grow_machine.py",
        "before": "        _act = grow_result(slug, False, _dwhy[:900])",
        "after": "        _act = {\"do\": \"none\", \"round\": 0, \"detail\": \"\"}",
        "run": ["scripts/grow_machine.py"],
    },
    # ─── 2026-09-21・Codex177の指摘（掃除の入口／作りの指紋の入れ子）───
    {
        "why": "★材料として読む入口だけ、掃除のあとの見張りを通さない"
               "（★collect_evidence は生HTMLのときここを呼ぶので、"
               "別名の投稿欄が足されたページが材料へ混ざる★）★",
        "file": "scripts/user_area.py",
        "before": "    got = readable_text(clean_html(html, url, ua))",
        "after": "    got = visible_text(html, url, ua)",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "★作りの指紋から、入れ子の深さを外す"
               "（★開き札の並びを保ったまま閉じ札だけ動かすと、"
               "箱の持ち分が変わっても同じ指紋になる★）★",
        "file": "scripts/user_area.py",
        "before": "            self.rows.append(f\"{depth}|{tag}|{cls}|"
                  "{d.get('id') or ''}\")",
        "after": "            self.rows.append(f\"{tag}|{cls}|"
                 "{d.get('id') or ''}\")",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "★閉じ札の来ないタグも深さに積む"
               "（★画像が1つあるだけで、以後の深さが全部ずれる★）★",
        "file": "scripts/user_area.py",
        "before": "            if tag not in _VOID_TAGS:",
        "after": "            if True:",
        "run": ["scripts/user_area.py"],
    },
    # ─── 2026-09-21・検索に載った新台を、育成レーンが見続ける（台帳#702）───
    {
        "why": "★検索に載った瞬間に、育成レーンが見なくなる"
               "（★記事直しは消す・言い換えるだけなので、"
               "載ったあとは誰も空の欄を埋められない＝実測13機種・91件★）★",
        "file": "scripts/grow_machine.py",
        "before": "        if has_unconfirmed(str(m.get(\"slug\") or \"\")):",
        "after": "        if False:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★空の欄が残っているかを見ずに、いつも残っていることにする"
               "（★育て終わった機種を毎日見に行き続ける★）★",
        "file": "scripts/grow_machine.py",
        "before": "    return _walk(detail)",
        "after": "    return True",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★作り直すと検索から外れる機種を、そのまま書く"
               "（★読者に見えていた記事が、黙って検索から消える★）★",
        "file": "scripts/grow_machine.py",
        "before": ("    if out[\"was\"] == \"AUTO_INDEXABLE\" "
                   "and out[\"now\"] != \"AUTO_INDEXABLE\":"),
        "after": "    if False:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★Pythonの版をコメントから読む"
               "（実際の設定ではなくコメントを読み、ずれが緑になる）★",
        "file": "scripts/pre_push_check.py",
        "before": '        out[rel] = hits[0] if len(hits) == 1 else None',
        "after": "        out[rel] = hits[0] if hits else None",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★文字参照で書いた方向制御を素通りさせる"
               "（ブラウザは &#x202e; を解釈するので、書き方を変えるだけで"
               "前回塞いだ穴が残る）★",
        "file": "scripts/publish_new_machine.py",
        "before": "                   or _g.invisible_unsafe(_html.unescape(o))",
        "after": "                   or None",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★見出しが「あるだけ」で通す"
               "（[\"\", \"\"] は列数もそろうので通り、"
               "読者には見出しの無い値だけが出る）★",
        "file": "scripts/publish_new_machine.py",
        "before": ("    return all(isinstance(h, str)"
                   " and _ba_h.visible_text(h, markdown=False)\n"
                   "               for h in headers)"),
        "after": "    return True",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★settei を見出し検査の対象から外す"
               "（settei のJSは headers.map を直接呼ぶので"
               "見出しが無いとページごと描かれない）★",
        "file": "scripts/publish_new_machine.py",
        "before": '            elif (sec.get("type") in ("table", "settei")',
        "after": '            elif (sec.get("type") in ("table",)',
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★settei に本文を置けるようにする"
               "（描画器は描かないので、読者には出ない）★",
        "file": "scripts/publish_new_machine.py",
        "before": ('        if sec.get("type") == "settei"'
                   ' and "body" in sec:'),
        "after": "        if False:",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★改行まで止める"
               "（CRLF由来の \\r が混ざるだけで、その機種が公開できなくなる）★",
        "file": "scripts/gates.py",
        "before": "        if cat in _INVISIBLE_CATS and ch not in _ALLOWED_WS:",
        "after": "        if cat in _INVISIBLE_CATS:",
        "run": ["scripts/publish_new_machine.py"],
    },
    # ★★「混ざった方向制御文字を素通りさせる」（1段目 invisible_unsafe(o) を消す）は外した★★
    #   （2026-10-10）＝2段目 invisible_unsafe(html.unescape(o)) が1段目を丸ごと含む
    #   （unescape は生の U+202E を残す）ので、1段目だけ壊しても必ず2段目が止め、
    #   ★この壊し方は決して赤くならない★（9/3から毎回「守られていません」だった。
    #   CIは --fast でこのファイルを飛ばすので気づかなかった）。
    #   2段目の壊し方は上の「文字参照で書いた方向制御を素通りさせる」が見ている。
    {
        "why": "★描き方が違う型を同じ物差しで測る"
               "（settei の「** **」は画面に出るのに空と数える）★",
        "file": "scripts/recheck.py",
        "before": '    _md = section.get("type") != "settei"',
        "after": "    _md = True",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★ハングル埋め字を「文字あり」に数える"
               "（読者には何も見えない箱が公開される）★"
               "／★直す前の壊し方は何も壊していなかった★"
               "＝Cf は手前で落ち、Cc は最後の字形判定で落ちるので"
               "結果が変わらず、別の失敗を「捕まえた」と読んでいた"
               "（2026-09-03・Codexの6回目の指摘2）",
        "file": "scripts/build_new_article.py",
        "before": '    (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),',
        "after": '    (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),',
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★Markdownだけの中身を「文字あり」に数える"
               "（読者には何も見えない箱が公開される）★",
        "file": "scripts/build_new_article.py",
        "before": '    h = re.sub(r"<[^>]*>", "", h)',
        "after": '    h = h',
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★type=table でも直下の rows を数える"
               "（描画器は tables しか読まないので見出しだけになる）★",
        "file": "scripts/build_new_article.py",
        "before": ('    if sec.get("type") == "table":\n'
                   '        sec = {k: v for k, v in sec.items()'
                   ' if k != "rows"}'),
        "after": "    if False:\n        sec = dict(sec)",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★型を書かない表も「中身あり」に数える"
               "（描画側は描かないので、見出しだけのページが読者に届く）★",
        "file": "scripts/build_new_article.py",
        "before": ('    if not isinstance(sec, dict)'
                   ' or sec.get("type") not in TABLE_TYPES:\n'
                   "        return 0"),
        "after": "    if not isinstance(sec, dict):\n        return 0",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★表の入れ物だけで「中身あり」にする"
               "（見出しだけで本文のないページが読者に届く）★",
        "file": "scripts/build_new_article.py",
        "before": "        tables = renderable_tables(sec)",
        "after": '        tables = sec.get("tables") or []',
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★行の数え方が読めないとき「中身あり」に倒す"
               "（守りが黙って消える）★",
        "file": "scripts/build_new_article.py",
        "before": "    if why:\n        return 0\n    return int(n or 0)",
        "after": "    return 1",
        "run": ["scripts/audit_site.py"],
    },
    # ─── 2026-09-05・項目23（CLAUDE.mdの肥大）の守り ────────────
    {
        "why": "★大きさを一切見なくする"
               "（閾値を250KBへ上げた意味が無くなり、"
               "どこまで膨らんでも黙る）★",
        "file": "scripts/audit_site.py",
        "before": "    if size > CLAUDE_MD_LIMIT:",
        "after": "    if False:",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★CLAUDE.mdが在るときに、対照実験を呼ばない"
               "（守りが死んでも誰も気づかない＝罠㉞）★",
        "file": "scripts/audit_site.py",
        "before": ("    return (_claude_md_problems(path.stat().st_size, text)\n"
                   "            + _check_23_selftest())"),
        "after": "    return _claude_md_problems(path.stat().st_size, text)",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★CLAUDE.mdが無いとき（CI・clone）に、対照実験を呼ばない"
               "（★CIでは必ずこちらの道を通る★）★",
        "file": "scripts/audit_site.py",
        "before": ("    if not path.is_file():\n"
                   "        # 家PC等でファイルが無い環境では中身は見ない"
                   "（★対照実験は続ける★）\n"
                   "        return _check_23_selftest()"),
        "after": ("    if not path.is_file():\n"
                  "        # 家PC等でファイルが無い環境では中身は見ない"
                  "（★対照実験は続ける★）\n"
                  "        return []"),
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★判定だけを入口から外す（対照実験は残す）"
               "＝合図・登録の検査に助けられて緑のまま通り、"
               "★255KBのCLAUDE.mdでも0件★になる（罠④）★",
        "file": "scripts/audit_site.py",
        "before": ("    return (_claude_md_problems(path.stat().st_size, text)\n"
                   "            + _check_23_selftest())"),
        "after": "    return _check_23_selftest()",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★大きさを1バイト小さく渡す"
               "（ちょうど閾値+1のファイルを見逃す＝境界がずれる）★",
        "file": "scripts/audit_site.py",
        "before": "    return (_claude_md_problems(path.stat().st_size, text)",
        "after": "    return (_claude_md_problems(path.stat().st_size - 1, text)",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★バイト数ではなく文字数で判定する"
               "（日本語ばかりのCLAUDE.mdは実際の3分の1に見え、"
               "肥大しても永久に鳴らない）★",
        "file": "scripts/audit_site.py",
        "before": "    return (_claude_md_problems(path.stat().st_size, text)",
        "after": "    return (_claude_md_problems(len(text), text)",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★履歴への参照が消えても黙る"
               "（退避の決まりごと消えたことに気づけない）★",
        "file": "scripts/audit_site.py",
        "before": '    if "CLAUDE_history.md" not in text:',
        "after": "    if False:",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★新台の記事が空っぽでも通す"
               "（読者の画面が真っ白になる＝2026-09-03にCodexが見つけた穴）★",
        "file": "scripts/audit_site.py",
        "before": "        for ng in _ba56.article_contract_problems(d):\n"
                  "            ngs.append(f\"{slug}: {ng}\")",
        "after": "        for ng in []:\n"
                 "            ngs.append(f\"{slug}: {ng}\")",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★新台経路の機種を1つも見ない★"
               "（見張りが空振りする）",
        "file": "scripts/audit_site.py",
        "before": '        if "publication_policy" not in m:\n'
                  "            continue\n"
                  "        slug = m[\"slug\"]",
        "after": '        if "publication_policy" in m:\n'
                 "            continue\n"
                 "        slug = m[\"slug\"]",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★56の対照実験そのものを黙らせる★"
               "（見張りが働いているかを誰も確かめなくなる）",
        "file": "scripts/audit_site.py",
        "before": "    return ngs + _check_56_selftest()",
        "after": "    return ngs",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★タスクの契約が消えても黙って通す"
               "（見張りが静かに消え、止めたタスクの手順が生き返る）★",
        "file": "scripts/audit_site.py",
        "before": '        return {}, ("★タスクの契約がありません★"\n'
                  '                    "（置き場はあるのに契約が無い＝見張りが効きません）")',
        "after": '        return {}, ""',
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★道筋の無い裸のファイル名まで実在検査する"
               "（どこにあるか分からないものを探して、誤って手順書を止める）★",
        "file": "scripts/audit_site.py",
        "before": '                if "/" in tok or "\\\\" in tok:',
        "after": "                if True:",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★関所の本体から早見表の点検を外す"
               "（引き金の試験だけでは捕まらず、昨日と同じことが起きる）★",
        "file": "scripts/pre_push_check.py",
        "before": "    _hub_ng = hub_check_problem(changed, _hub_run)",
        "after": '    _hub_ng = ""',
        "run": ["scripts/pre_push_check.py"],
    },
    # ─── 2026-09-01・早見表が古いままかを見る関所 ─────────────
    {
        "why": "★早見表が古いことを見つけない"
               "（並べ替えたのに作り直さず、CIが赤いまま公開される）★",
        "file": "scripts/build_hub_pages.py",
        "before": "        elif got != built[rel]:",
        "after": "        elif False:",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★早見表のページが消えたのを見逃す"
               "（作り直したら生まれるページを『無いだけ』で通す）★",
        "file": "scripts/build_hub_pages.py",
        "before": '            out.append(f"{rel}（ありません）")',
        "after": "            pass",
        "run": ["scripts/build_hub_pages.py"],
    },
    # ─── 2026-10-25・ランキングの数字を記事の狙い目にそろえる ─────────────
    {
        "why": "★ランキングが様子見の入口（caution）を狙い目として出す"
               "（カバネリ430G・記事はST間590G）★",
        "file": "scripts/build_hub_pages.py",
        "before": "    g = _td.effective_good(conf, _td.default_rate(c) if rate is None else rate)",
        "after": '    g = conf.get("caution")',
        "run": ["scripts/build_hub_pages.py"],
    },
    # ─── 2026-11-16・期待値ランキングの行は5.6枚交換の線にそろえる ─────────────
    {
        "why": "★期待値ランキングが既定の交換率（バンドリは等価）の線を出し、5.6枚にそろわない★",
        "file": "scripts/build_hub_pages.py",
        "before": "    rk = EV_RATE if EV_RATE in keys else None",
        "after": "    rk = None",
        "run": ["scripts/build_hub_pages.py"],
    },
    # ─── 2026-11-06・朝一リセットの「リセット後すぐ狙い目に入る機種」 ─────────────
    {
        "why": "★リセット後0Gでない交換率まで「すぐ狙い目」として挙げる"
               "（モンキーターンVの6.5枚は100G〜）★",
        "file": "scripts/build_hub_pages.py",
        "before": "    return [(_td.rate_label(c, k) or k) for k in keys if _td.effective_good(conf, k) == 0]",
        "after": "    return [(_td.rate_label(c, k) or k) for k in keys]",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★表の前の一覧が何度描かれても気づかない★",
        "file": "scripts/build_hub_pages.py",
        "before": "        for key in (\"pre\", \"list\"):",
        "after": "        for key in (\"list\",):",
        "run": ["scripts/build_hub_pages.py"],
    },
    # ─── 2026-11-07・ランキング上位10の恩恵の一言・ランキング専用タスク ─────────────
    {
        "why": "★恩恵の一言を11位以下にも出す（上位10だけの約束が破れる）★",
        "file": "scripts/build_hub_pages.py",
        "before": "        note = note_fn(r) if (note_fn and i <= TOP_DETAIL) else None",
        "after": "        note = note_fn(r) if note_fn else None",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★恩恵の一言をタグとして出す（文字として出さない）★",
        "file": "scripts/build_hub_pages.py",
        "before": "            html.append(f'            <span class=\"rank-note\">{esc(note)}</span>')",
        "after": "            html.append(f'            <span class=\"rank-note\">{note}</span>')",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★ランキングに新台経路の機種を入れる★（記事に狙い目が出ていないものまで）",
        "file": "scripts/build_hub_pages.py",
        "before": "    return [r for r in rows if r.get(\"status\") != \"preview\"\n"
                  "            and (r.get(\"mclass\", \"LEGACY_COMPLETE\") == \"LEGACY_COMPLETE\"\n",
        "after": "    return [r for r in rows if r.get(\"status\") != \"preview\"\n"
                  "            and (True\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★タスクが確かめる上位10が、ページの上位10とずれる★",
        "file": "scripts/build_hub_pages.py",
        "before": "        return dataset_C(ranked)[:TOP_DETAIL]",
        "after": "        return dataset_C(ranked)[:TOP_DETAIL + 1]",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★恩恵の一言の根拠の指紋に、記録の値を入れない（値が変わっても照合が知らせない）★",
        "file": "scripts/ranking_note.py",
        "before": '    core = {"value": r.get("value"), "sources": srcs, "official_url": str(r.get("official_url") or "")}\n',
        "after": '    core = {"sources": srcs, "official_url": str(r.get("official_url") or "")}\n',
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★恩恵の一言の根拠の指紋に、出典の逐語を入れない（引用が変わっても照合が知らせない）★",
        "file": "scripts/ranking_note.py",
        "before": '    core = {"value": r.get("value"), "sources": srcs, "official_url": str(r.get("official_url") or "")}\n',
        "after": '    core = {"value": r.get("value"), "official_url": str(r.get("official_url") or "")}\n',
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★恩恵の一言の根拠の指紋に、どの機種の記録か（official_url）を入れない★",
        "file": "scripts/ranking_note.py",
        "before": '    core = {"value": r.get("value"), "sources": srcs, "official_url": str(r.get("official_url") or "")}\n',
        "after": '    core = {"value": r.get("value"), "sources": srcs}\n',
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★恩恵の一言の照合を記録まるごとの指紋に戻す（日付・同定の一文が変わるだけで番兵が🟠を出す）★",
        "file": "scripts/ranking_note.py",
        "before": "                elif not cited_matches(recs[k], sha):\n",
        "after": "                elif record_sha(recs[k]) != sha:\n",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★古い控え（記録まるごとの指紋）を照合せずに通す★",
        "file": "scripts/ranking_note.py",
        "before": "    return record_sha(rec) == stored\n",
        "after": "    return True\n",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★恩恵の一言に、記録に無い数字を書ける（数字を作る）★",
        "file": "scripts/ranking_note.py",
        "before": "    made = [n for n in plain_numbers(text) if n not in allowed]",
        "after": "    made = []",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★リセットの一言を天井の記録で裏付けられる（別の事実を根拠にする）★",
        "file": "scripts/ranking_note.py",
        "before": "        if _cv.base_field(k) != RECORD_BASE[ranking]:",
        "after": "        if False:",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★恩恵の一言を判断者1人で書ける★",
        "file": "scripts/ranking_note.py",
        "before": "    if judges not in _cv.JUDGE_PAIRS:",
        "after": "    if False:",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★置き場に手で置かれた決まり外の一言を、読む側がそのまま出す★",
        "file": "scripts/ranking_note.py",
        "before": "            bad = text_problems(v)",
        "after": "            bad = []",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★名指しした記録が書いたあとに変わっても気づかない★",
        "file": "scripts/ranking_note.py",
        "before": "                elif not cited_matches(recs[k], sha):",
        "after": "                elif False:",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★です・ますで終わらない一言を通す★",
        "file": "scripts/ranking_note.py",
        "before": "        if not core.endswith(_ENDINGS):",
        "after": "        if False:",
        "run": ["scripts/ranking_note.py"],
    },
    # ★★ホールにほとんど無い機種をランキングから外す（2026-11-09）★★
    {
        "why": "★設置店舗がちょうど線の機種まで外す（線の数え方がずれる）★",
        "file": "scripts/hall_presence.py",
        "before": '    return {s for s, e in data["machines"].items() if e["stores"] < line}',
        "after": '    return {s for s, e in data["machines"].items() if e["stores"] <= line}',
        "run": ["scripts/hall_presence.py"],
    },
    {
        "why": "★取れない機種が毎回先頭に居座り、ほかの機種を確かめられない★",
        "file": "scripts/hall_presence.py",
        "before": '                               data["tries"].get(su[0], ""), order[su[0]]))',
        "after": '                               (data["machines"].get(su[0]) or {}).get("checked", ""), order[su[0]]))',
        "run": ["scripts/hall_presence.py"],
    },
    {
        "why": "★結び直した機種で、前のページの店舗数を残したまま外す★",
        "file": "scripts/hall_presence.py",
        "before": '        if old_e and old_e.get("url") != u:',
        "after": '        if False:',
        "run": ["scripts/hall_presence.py"],
    },
    {
        "why": "★結び付けの控えが丸ごと読めないのに、取り直しが正常に終わる★",
        "file": "scripts/hall_presence.py",
        "before": "    _lb.load()\n    _pm.load()\n",
        "after": "    _pm.load()\n",
        "run": ["scripts/hall_presence.py"],
    },
    {
        "why": "★説明文と本文で店舗数が食い違うページを読む★",
        "file": "scripts/hall_presence.py",
        "before": "    if meta[0] != body[0]:",
        "after": "    if False:",
        "run": ["scripts/hall_presence.py"],
    },
    # ★★新台をランキングに入れる（2026-11-09）★★
    {
        "why": "★記事に狙い目が出ていない新台もランキングに入る★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if not _tp.synced(m, detail):\n        return out\n    out[\"ok\"] = True",
        "after": "    out[\"ok\"] = True",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★「入れてよい」の印が真偽値でなくても新台が入る★",
        "file": "scripts/build_hub_pages.py",
        "before": "                 or (str(r.get(\"mclass\")).startswith(\"AUTO_\") and r.get(\"auto_ok\") is True))]",
        "after": "                 or (str(r.get(\"mclass\")).startswith(\"AUTO_\") and r.get(\"auto_ok\")))]",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★新台の天井の +α が表で落ちる★",
        "file": "scripts/build_hub_pages.py",
        "before": "n, \"+α\" if True in plus else \"\")",
        "after": "n, \"\")",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★記事の天井の欄に無い数で新台を天井ランキングに並べる★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if len(plus) != 1 or len(counters) != 1 or \"?\" in counters:\n        return out",
        "after": "    if len(plus) > 1 or len(counters) > 1 or \"?\" in counters:\n        return out",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★+α 付きと無しが両方ある新台の天井を決めつけて並べる★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if len(plus) != 1 or len(counters) != 1 or \"?\" in counters:\n        return out",
        "after": "    if not plus or len(counters) != 1 or \"?\" in counters:\n        return out",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★新台を2AIの結び付けの候補に出す（識別のページを使わない）★",
        "file": "scripts/hall_presence.py",
        "before": "    return [s for s in vis + rest if s not in b and s not in autos]",
        "after": "    return [s for s in vis + rest if s not in b]",
        "run": ["scripts/hall_presence.py"],
    },
    {
        "why": "★番人が新台の設置の古さ・ページの食い違いを見ない★",
        "file": "scripts/hall_presence.py",
        "before": "        if s in autos:\n            want = autos[s]",
        "after": "        if False:\n            want = autos[s]",
        "run": ["scripts/hall_presence.py"],
    },
    {
        "why": "★DMMの機種ページで確かめていない識別で新台の設置を数える★",
        "file": "scripts/hall_presence.py",
        "before": "        ok = idt.get(\"identity_binding\") == \"DMM_MACHINE_PAGE\" and bool(DMM_URL_RE.match(u or \"\"))",
        "after": "        ok = bool(DMM_URL_RE.match(u or \"\"))",
        "run": ["scripts/hall_presence.py"],
    },
    {
        "why": "★新台の天井を tenjo_verdict で書ける（育成で消える・ランキングは使わない）★",
        "file": "scripts/tenjo_verdict.py",
        "before": "    if \"publication_policy\" in m:\n        return [f\"{slug} は新台です",
        "after": "    if False:\n        return [f\"{slug} は新台です",
        "run": ["scripts/tenjo_verdict.py"],
    },
    {
        "why": "★記事データが変わっても、早見表の点検が呼ばれない★",
        "file": "scripts/pre_push_check.py",
        "before": "            \"assets/data/machine-details/\", \"scripts/target_projection.py\",",
        "after": "            \"scripts/target_projection.py\",",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★新台を入れる判定の道具が変わっても、早見表の点検が呼ばれない★",
        "file": "scripts/pre_push_check.py",
        "before": "            \"assets/data/machine-details/\", \"scripts/target_projection.py\",",
        "after": "            \"assets/data/machine-details/\",",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★番人が外した機種の古さを見ない（増えても戻らない）★",
        "file": "scripts/hall_presence.py",
        "before": "    cands = candidates(rows)\n    for s in cands:\n        # ★取り直しと同じ道でURLを決める★",
        "after": "    cands = visible(rows)\n    for s in cands:\n        # ★取り直しと同じ道でURLを決める★",
        "run": ["scripts/hall_presence.py"],
    },
    {
        "why": "★外すと決めた機種がランキングに残る★",
        "file": "scripts/build_hub_pages.py",
        "before": '    return [r for r in ranked_rows(rows) if r["slug"] not in excluded]',
        "after": '    return ranked_rows(rows)',
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★ランキングではないスルー天井の一覧からも消える★",
        "file": "scripts/build_hub_pages.py",
        "before": "    D = dataset_D(ranked)      # スルー天井の一覧はランキングではないので外さない",
        "after": "    D = dataset_D(pool)",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★外した機種があっても、読者にそう書かない★",
        "file": "scripts/build_hub_pages.py",
        "before": "        + (CUT_NOTE if a_cut else \"\")",
        "after": "        + \"\"",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★設置の控えを変えても、早見表の点検が呼ばれない★",
        "file": "scripts/pre_push_check.py",
        "before": '            "assets/data/hall-presence.json", "scripts/hall_presence.py",\n',
        "after": '\n',
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★昔からある機種の結び付けを判断者1人で控えられる★",
        "file": "scripts/legacy_binding.py",
        "before": '    if _cv.judges_pair(e.get("by") or []) is None:',
        "after": '    if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★結び付けの理由なしで控えられる★",
        "file": "scripts/legacy_binding.py",
        "before": '    if len(str(e.get("why") or "").strip()) < WHY_MIN:',
        "after": '    if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★DMMの機種ページではないURLに結べる★",
        "file": "scripts/legacy_binding.py",
        "before": '    if not DMM_URL_RE.match(url):',
        "after": '    if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★根拠の逐語の長さを見ない（短い語だけで結べる）★",
        "file": "scripts/legacy_binding.py",
        "before": '    if not PROOF_MIN <= len(pr) <= PROOF_MAX:',
        "after": '    if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★もう identity を持つ機種にも結べる★",
        "file": "scripts/legacy_binding.py",
        "before": '    elif _ident_url(hit[0]):',
        "after": '    elif False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★一覧の別の機種が使っているURLに結べる★",
        "file": "scripts/legacy_binding.py",
        "before": '        if _ident_url(m) and _ident_url(m) == url:',
        "after": '        if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★待ち行列の新台が使っているURLに結べる★",
        "file": "scripts/legacy_binding.py",
        "before": '        if _pm.find_by_url(_pm.load(), url):',
        "after": '        if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★1つのURLに2つの機種を結べる★",
        "file": "scripts/legacy_binding.py",
        "before": '        if s != slug and norm_url((old or {}).get("url")) == url:',
        "after": '        if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★1つの機種を2つのURLに結べる★",
        "file": "scripts/legacy_binding.py",
        "before": '    if old and norm_url(old.get("url")) != url:',
        "after": '    if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★ページに無い根拠の逐語で結べる★",
        "file": "scripts/legacy_binding.py",
        "before": '    if _cv.page_form(e["proof"]) not in text:',
        "after": '    if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★手で書き換えた・使えなくなった結び付けを、読む側がそのまま使う★",
        "file": "scripts/legacy_binding.py",
        "before": '    bad = entry_problems(slug, e, ms)',
        "after": '    bad = []',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★確定値の記録が、昔からある機種の結び付けを引かない★",
        "file": "scripts/confirmed_values.py",
        "before": '        _hit_lb = _lb.slug_for_url(official_url)',
        "after": '        _hit_lb = None',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★結び付けの控えの鍵を別の機種へ移しても、その機種として通る★",
        "file": "scripts/legacy_binding.py",
        "before": '    if e.get("seal") != seal(slug, e):',
        "after": '    if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★一覧の機種名が結んだときと変わっても、結び付けを使う★",
        "file": "scripts/legacy_binding.py",
        "before": '    if not name or name != str(e.get("name") or ""):',
        "after": '    if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★あとで待ち行列の新台が同じURLを使っても、結び付けを使う★",
        "file": "scripts/legacy_binding.py",
        "before": '        if _pm.find_by_url(_pm.load(), want):',
        "after": '        if False:',
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★待ち行列が読めなくても、結び付けを使う★",
        "file": "scripts/legacy_binding.py",
        "before": "        raise PendingUnreadable(\"待ち行列が読めないので結び付けを使えません（%s）\" % str(ex)[:60])",
        "after": "        pass",
        "run": ["scripts/legacy_binding.py"],
    },
    {
        "why": "★天井の欄を、読んだあとに変わった値の上から書く★",
        "file": "scripts/tenjo_verdict.py",
        "before": "            if before[k] != _cur(m, k):",
        "after": "            if False:",
        "run": ["scripts/tenjo_verdict.py"],
    },
    {
        "why": "★天井の欄に、記録にも今の表にも無い数字を書ける★",
        "file": "scripts/tenjo_verdict.py",
        "before": "    made = [n for n in nums if n not in allowed]",
        "after": "    made = []",
        "run": ["scripts/tenjo_verdict.py"],
    },
    {
        "why": "★天井ランキングの並びの値と表の書き方が食い違ってよい★",
        "file": "scripts/tenjo_verdict.py",
        "before": "    if g is not None and str(g) not in _rn.plain_numbers(disp):",
        "after": "    if False:",
        "run": ["scripts/tenjo_verdict.py"],
    },
    {
        "why": "★天井の欄を判断者1人で直せる★",
        "file": "scripts/tenjo_verdict.py",
        "before": "    if judges not in _cv.JUDGE_PAIRS:",
        "after": "    if False:",
        "run": ["scripts/tenjo_verdict.py"],
    },
    {
        "why": "★同じ日に動かし直すと、同じ件をもう一度やる★",
        "file": "scripts/ranking_queue.py",
        "before": "        if tried == today:",
        "after": "        if False:",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★読めなかった日も「確かめ終えた」と数え、確かめていないのに一周したことになる★",
        "file": "scripts/ranking_queue.py",
        "before": "    if result in DONE_RESULTS:\n        e[\"done_at\"] = today",
        "after": "    if True:\n        e[\"done_at\"] = today",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★読めない件を「まだの件」と同じ並びに置く（リセットが読めない日が続くと天井へ永久に進まない）★",
        "file": "scripts/ranking_queue.py",
        "before": "    return (first + fresh + mixed)[:max(0, n - done_today)]",
        "after": "    return (first + sorted(fresh + retry, key=lambda it: (order[it[0]], it[2])) + old)[:max(0, n - done_today)]",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★動かし直すと、今日すでに試した件の数を差し引かず1日の件数を超える★",
        "file": "scripts/ranking_queue.py",
        "before": "    return (first + fresh + mixed)[:max(0, n - done_today)]",
        "after": "    return (first + fresh + mixed)[:max(0, n)]",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★割り当ての控えの中身が壊れていても読む（番人が「進んでいない」と取り違える）★",
        "file": "scripts/ranking_queue.py",
        "before": "        if rk not in RANKINGS or not slug or not isinstance(e, dict):",
        "after": "        if False:",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★機種一覧から消えた機種の一言を取り下げられない★",
        "file": "scripts/ranking_note.py",
        "before": "    if dec.get(\"decision\") != \"NO_NOTE\" and \\\n",
        "after": "    if True and \\\n",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★桁区切り（1,000）を外さず、正しい数字を「記録に無い」と断る★",
        "file": "scripts/ranking_note.py",
        "before": "    return _dn.signed_numbers(_THOUSANDS.sub(\"\", str(s)))",
        "after": "    return _dn.signed_numbers(str(s))",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★漢数字の数量を通す（記録に無い数値の検査を素通りする）★",
        "file": "scripts/ranking_note.py",
        "before": "    if _KANJI_NUM.search(t):",
        "after": "    if False:",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★一言が変わらなくても「変わった」と返す（手順が変更の無いコミットで止まる）★",
        "file": "scripts/ranking_note.py",
        "before": "    if before == after:\n        print(",
        "after": "    if False:\n        print(",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★無人の最中に、コミットされていないスクリプトで一言を書く★",
        "file": "scripts/ranking_note.py",
        "before": "    bad_code = unattended_code_problem()\n",
        "after": "    bad_code = \"\"\n",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★照合が指紋しか見ず、判断者・数値が決まりに合わない控えを通す★",
        "file": "scripts/ranking_note.py",
        "before": "                for x in again:\n",
        "after": "                for x in []:\n",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★いま上位10に出ていない一言の指摘で、夕方の枠を使わせる★",
        "file": "scripts/ranking_note.py",
        "before": "        (now if key in shown else later).append(b)",
        "after": "        now.append(b)",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★G数の天井の記録があるのに、理由なしでランキングから外せる★",
        "file": "scripts/tenjo_verdict.py",
        "before": "            and len(str(dec.get(\"exclude_why\") or \"\").strip()) < MIN_WHY:",
        "after": "            and False:",
        "run": ["scripts/tenjo_verdict.py"],
    },
    {
        "why": "★読めない件を全部先に置く（読めない件が続くかぎり、確かめ終えた件の確かめ直しに枠が回らない）★",
        "file": "scripts/ranking_queue.py",
        "before": "    return (first + fresh + mixed)[:max(0, n - done_today)]",
        "after": "    return (first + fresh + retry + old)[:max(0, n - done_today)]",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★いまランキングに入っている機種を、記録を名指しせず理由なしで外せる★",
        "file": "scripts/tenjo_verdict.py",
        "before": "                      or effective_games(m) is not None) \\\n",
        "after": "                      or False) \\\n",
        "run": ["scripts/tenjo_verdict.py"],
    },
    {
        "why": "★天井の表示に漢数字の数量を書ける（記録に無い数値の検査を素通りする）★",
        "file": "scripts/tenjo_verdict.py",
        "before": "    if _rn._KANJI_NUM.search(text):",
        "after": "    if False:",
        "run": ["scripts/tenjo_verdict.py"],
    },
    {
        "why": "★上位10に出ていない機種の記録が壊れているだけで、照合ぜんたいが止まる★",
        "file": "scripts/ranking_note.py",
        "before": "                recs = records_of(slug)\n            except Exception as e:",
        "after": "                recs = records_of(slug)\n            except ZeroDivisionError as e:",
        "run": ["scripts/ranking_note.py"],
    },
    {
        "why": "★前に確かめ終えた件が失敗し続けると、確かめ終えた件として先に並び続け、ほかの件へ進まない★",
        "file": "scripts/ranking_queue.py",
        "before": "        return bool(e.get(\"tried_at\")) and str(e.get(\"result\") or \"\") not in DONE_RESULTS",
        "after": "        return bool(e.get(\"tried_at\")) and not e.get(\"done_at\")",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★tenjo_games が無く limit で並んでいる機種を、理由なしでランキングから外せる★",
        "file": "scripts/tenjo_verdict.py",
        "before": "    return m[\"tenjo_games\"] if \"tenjo_games\" in m else _bh._scalar_limit(m.get(\"limit\"))",
        "after": "    return m.get(\"tenjo_games\")",
        "run": ["scripts/tenjo_verdict.py"],
    },
    {
        "why": "★同じ日に動かし直すたびに選び直し、交互の順番が最初（失敗側）へ戻って偏る★",
        "file": "scripts/ranking_queue.py",
        "before": "    if plan.get(\"date\") == today:",
        "after": "    if False:",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★今日の割り当ての控えが壊れていても読む★",
        "file": "scripts/ranking_queue.py",
        "before": "        _dt.date.fromisoformat(str(plan.get(\"date\")))",
        "after": "        pass",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★控えた割り当てを使い回すとき、割り当ての外で今日やった件を差し引かず1日5件を超える★",
        "file": "scripts/ranking_queue.py",
        "before": "        return left[:max(0, n - done_today)], None",
        "after": "        return left, None",
        "run": ["scripts/ranking_queue.py"],
    },
    {
        "why": "★ランキングのタスクが共通の締切（翌朝11:00）まで相談を続け、夜の新台タスクとぶつかる★",
        "file": "scripts/task_guard.py",
        "before": "    return str(per.get(str(task)) or b.get(\"deadline_hhmm\") or \"\")",
        "after": "    return str(b.get(\"deadline_hhmm\") or \"\")",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★ランキングのタスクが締切を過ぎても新しい機種を担当する★",
        "file": "scripts/task_guard.py",
        "before": "    if str(task) in (_bud.get(\"deadline_by_task\") or {}) and past_deadline(deadline_for(task, _bud), now_hhmm):",
        "after": "    if False:",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★ランキングが画面から外した欄の数字を出す★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if not isinstance(conf, dict) or _td.is_off(conf):\n        return None",
        "after": "    if not isinstance(conf, dict):\n        return None",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★リセットランキングにpt（ポイント）の機種をGとして並べる（ゴジラ570G）★",
        "file": "scripts/build_hub_pages.py",
        "before": '        if r["unit"] != "G":',
        "after": "        if False:",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★ランキングの欄の呼び名が記事と違う（カバネリのST間が通常と出る）★",
        "file": "scripts/build_hub_pages.py",
        "before": '            return str(x["label"])',
        "after": "            return fallback",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★狙い目の線の読み方を変えても早見表を見に行かない★",
        "file": "scripts/pre_push_check.py",
        "before": '            "scripts/safe_json.py", "scripts/target_display.py", "guide-",',
        "after": '            "scripts/safe_json.py", "guide-",',
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★印のあるトップページを触っても見に行かない（手で戻した狙い目が素通りする）★",
        "file": "scripts/pre_push_check.py",
        "before": '            "index.html",\n            # ★ランキング上位10の恩恵の一言★',
        "after": '            # ★ランキング上位10の恩恵の一言★',
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★ランキングの一言の置き場を触っても、早見表の点検を呼ばない（古いページのまま公開される）★",
        "file": "scripts/pre_push_check.py",
        "before": '            "assets/data/ranking-notes.json", "scripts/ranking_note.py",',
        "after": '            "scripts/ranking_note.py",',
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★ランキングの一言の形を決める道具を変えても、早見表の点検を呼ばない（読む側の検査を変えたのに作り直さない）★",
        "file": "scripts/pre_push_check.py",
        "before": '            "assets/data/ranking-notes.json", "scripts/ranking_note.py",',
        "after": '            "assets/data/ranking-notes.json",',
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★ランキングが狙い目なし（99999）を数字として出す★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if g is None or g >= _td.NO_TARGET:\n        return None\n    return g",
        "after": "    return g",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★印が選べない交換率を黙って共通の値で埋める★",
        "file": "scripts/build_hub_pages.py",
        "before": "        if rk not in rates:",
        "after": "        if False:",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★印が狙い目なし（99999）を数字として埋める★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if g is None or g >= _td.NO_TARGET:\n        raise ValueError",
        "after": "    if g is None:\n        raise ValueError",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★印のあるページを作り直さない（ガイドの狙い目が古いまま公開される）★",
        "file": "scripts/build_hub_pages.py",
        "before": "    return dict(built, **marked)",
        "after": "    return dict(built)",
        "run": ["scripts/build_hub_pages.py"],
    },
    # ─── 2026-10-25・機種ページ以外のページの文を2AIの決定どおりに直す ─────────────
    {
        "why": "★ガイドの文に、直す前に無い数字を足せる（数字を作る）★",
        "file": "scripts/fix_static_text.py",
        "before": "        if added:",
        "after": "        if False:",
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★ガイドの文で、直す前の文が無い・2回あるのに直す★",
        "file": "scripts/fix_static_text.py",
        "before": "        if n != 1:",
        "after": "        if False:",
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★ガイドの文を判断者1人で直せる★",
        "file": "scripts/fix_static_text.py",
        "before": "    if judges_pair(dec.get(\"by\") or []) is None:",
        "after": "    if False:",
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★決めたページ以外（機種ページのひな型など）を直せる★",
        "file": "scripts/fix_static_text.py",
        "before": "    if page not in PAGES:",
        "after": "    if False:",
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★機種ページ以外のページを、いつも同じページしか読まない（ほかのページの誤りが残り続ける）★",
        "file": "scripts/fix_static_text.py",
        "before": "    return min(pool, key=lambda pg: (seen.get(pg) or \"\", ROTATION.index(pg)))",
        "after": "    return pool[0]",
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★空や読めない印の中に数字を入れて、数字を作れる★",
        "file": "scripts/fix_static_text.py",
        "before": '    t = _MARK.sub(lambda m: " " if ok(m.group(1)) else m.group(2), text)',
        "after": '    t = _MARK.sub(lambda m: " ", text)',
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★直す範囲が重なっていても通す★",
        "file": "scripts/fix_static_text.py",
        "before": "        if b0 < a1:",
        "after": "        if False:",
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★複数の直しを前から当てて、位置がずれて指定と違う場所を書き換える★",
        "file": "scripts/fix_static_text.py",
        "before": '    pos = sorted(((src.index(e["before"]), e) for e in edits), key=lambda x: -x[0])',
        "after": '    pos = sorted(((src.index(e["before"]), e) for e in edits), key=lambda x: x[0])',
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★新台の行を「解析待ち」と言う（記事には天井・狙い目が載っている）★",
        "file": "scripts/build_hub_pages.py",
        "before": "        return (r.get(\"auto_target\") or AUTO_ROW_TEXT) if r.get(\"auto_ok\") else AUTO_ROW_TEXT\n",
        "after": "        return (r.get(\"auto_target\") or AUTO_ROW_TEXT) if r.get(\"auto_ok\") else \"解析待ち\"\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★天井ランキングから、G数天井と周期の天井の両方を持つ機種が漏れる★",
        "file": "scripts/build_hub_pages.py",
        "before": '        and (r.get("games_set") or not r["has_cycle"]) and r["rank_limit"] < SHALLOW_TENJO_LIMIT',
        "after": '        and not r["has_cycle"] and r["rank_limit"] < SHALLOW_TENJO_LIMIT',
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★並べ替えても早見表を見に行かない"
               "（関所が引き金を引かず、昨日と同じことが起きる）★",
        "file": "scripts/pre_push_check.py",
        "before": "            if p == w or p.startswith(w):",
        "after": "            if False:",
        "run": ["scripts/pre_push_check.py"],
    },
    # ─── 2026-09-01・対話セッション用スキルの見張り ────────────
    {
        "why": "★スキルが止めたタスクを実行しろと書いていても通す"
               "（消したタスクの手順が生き返る）★",
        "file": "scripts/audit_site.py",
        "before": '\n            if st in line and "を実行" in line:',
        "after": "\n            if False:",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★スキルが実在しないスクリプトを指していても通す"
               "（手順書が静かに古くなる）★",
        "file": "scripts/audit_site.py",
        "before": "        if not exists(rel):",
        "after": "        if False:",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★引用符の中の道筋を空白で切り直す"
               "（フォルダ名の全角スペースで道筋が切れ、実在するのに"
               "「無い」と言って朝の書き込みを全部止める＝2026-09-30）★",
        "file": "scripts/audit_site.py",
        "before": "                rest = _QUOTED.sub(\" \", s)",
        "after": "                rest = s",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★コマンド文字列の引用の中身を読まずに捨てる"
               "（bash -lc 'python 無いもの.py' を見逃す＝Codexの指摘）★",
        "file": "scripts/audit_site.py",
        "before": "                        work.append(inner)",
        "after": "                        pass",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★引用の中身を、道筋の形かどうか見ずに1つの道筋として読む"
               "（bash -lc 'python x.py' をまるごと道筋と読み、"
               "実在するのに「無い」と言う）★",
        "file": "scripts/audit_site.py",
        "before": "                    if _QUOTED_PATH.match(inner):",
        "after": "                    if inner.endswith((\".py\", \".sh\")):",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★二重引用符の中の \\\" を区切りとして読む"
               "（エスケープした道筋が全角スペースで切れ、実在するのに"
               "「無い」と言う＝Codexの4回目）★",
        "file": "scripts/audit_site.py",
        "before": "_QUOTED = re.compile(r'\"((?:[^\"\\\\]|\\\\.)*)\"|\\'([^\\']*)\\'')",
        "after": "_QUOTED = re.compile(r'\"([^\"]*)\"|\\'([^\\']*)\\'')",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★\\\" 以外の円記号まで外して戻す"
               "（C:\\\\Program Files\\\\… が壊れて実在するスクリプトを見逃す"
               "＝Codexの5回目）★",
        "file": "scripts/audit_site.py",
        "before": "                    inner = m.group(1).replace('\\\\\"', '\"') \\",
        "after": "                    inner = re.sub(r\"\\\\(.)\", r\"\\1\", m.group(1)) \\",
        "run": ["scripts/audit_site.py"],
    },
    # ─── 2026-08-30・git が読めなかったことを残す ────────────────
    {
        "why": "★git が読めなかったことを、その日の箱に記録しない"
               "（担当を断った理由が、その日のうちに誰にも見えない）★",
        "file": "scripts/task_guard.py",
        "before": "            _day(data)[\"git_unreadable\"] = dict(_rec_gw)",
        "after": "            pass",
        "run": ["scripts/task_guard.py"],
    },
    # ─── 2026-08-30・一覧とチェッカーの食い違いを全機種で見る ────────
    {
        "why": "★通常時のモードしか見ない"
               "（CZ間・AT間だけの機種を94件飛ばす・実測42件の食い違いが隠れる）★",
        "file": "scripts/recheck.py",
        "before": "    slots = _al.slots(checker)",
        "after": "    slots = [s for s in _al.slots(checker) "
                 "if s[\"mode\"] == \"通常\"]",
        "run": ["scripts/recheck.py"],
    },
    # ─── 2026-09-16・派生機と、材料側の救える落ち方（台帳#690） ──────────
    {
        "why": "★派生の印の検査を、ゆるい道だけに戻す"
               "（★厳しい道は手前で continue するので一度も動かない＝"
               "続編・SP版のページが『控えに残せる落ち方』で返り、"
               "本体の材料として登録できる★）★",
        "file": "scripts/model_code_lookup.py",
        "before": ("                    if _has_deriv_mark(" + chr(10)
                   + "                            [_ci.normalize_core(w) for w in raw[j + 1:]]):"),
        "after": ("                    if not strict_all_tail and _has_deriv_mark(" + chr(10)
                  + "                            [_ci.normalize_core(w) for w in raw[j + 1:]]):"),
        "run": ["scripts/model_code_lookup.py"],
        "issues": [690],
    },
    {
        "why": "★区切りの向こうの派生の印を、また tail に倒す"
               "（★括弧は区切りなので「（SP）」はここを通る＝"
               "落ちた理由を混ぜると、控えに残せる側へ落ちる★）★",
        "file": "scripts/model_code_lookup.py",
        "before": ("                    if _has_deriv_mark([_ci.normalize_core(w)" + chr(10)
                   + "                                        for a in after" + chr(10)
                   + "                                        for w in str(a).split()]):"),
        "after": "                    if False:",
        "run": ["scripts/model_code_lookup.py"],
        "issues": [690],
    },
    # ─── 2026-09-15・落ち方を3分類にして2AIへ回す（台帳#675） ──────────
    {
        "why": "★DMM側の明白な食い違いを、硬い落ち方から外す"
               "（★知らない符丁は2AIへ回すので、機種名・メーカー・導入月が"
               "明白に違うページまで問いになる。しかもDMM側は控えに残せないので"
               "毎晩同じ問いが出続ける★＝Codexの重大2）★",
        "file": "scripts/model_code_lookup.py",
        "before": '    "DMM_PAGE_UNREADABLE",       # 本文の構造を読めない',
        "after": '    # "DMM_PAGE_UNREADABLE",',
        "run": ["scripts/model_code_lookup.py"],
        "issues": [675],
    },
    {
        "why": "★符丁の数え方を、素の \"...\" だけに戻す"
               "（★f\"...\" で作る符丁を数え落とし、分類の取りこぼしに"
               "気づけない★＝Codexの重大2）★",
        "file": "scripts/model_code_lookup.py",
        "before": "    _ret = set(re.findall(r'return False, f?\"([A-Z_]+)[^\"]*\"', _src))",
        "after": "    _ret = set(re.findall(r'return False, \"([A-Z_]+)[^\"]*\"', _src))",
        "run": ["scripts/model_code_lookup.py"],
        "issues": [675],
    },
    {
        "why": "★知らない落ち方を、黙って外す側（硬い）に倒す"
               "（★新しい落ち方が増えるたびに、機種が静かに消える★）★",
        "file": "scripts/model_code_lookup.py",
        "before": "    if any(c in HARD_REASON_CODES for c in cs):\n"
                  "        return \"HARD_REJECT\"\n"
                  "    return \"REVIEW\"",
        "after": "    if any(c in REVIEW_REASON_CODES for c in cs):\n"
                 "        return \"REVIEW\"\n"
                 "    return \"HARD_REJECT\"",
        "run": ["scripts/model_code_lookup.py"],
        "issues": [675],
    },
    {
        "why": "★題の同定に落ちた時点で返す（メーカー欄の落ち方を符丁にしない）"
               "（★複合の落ち方が生成側から一度も出ない＝控えの器だけあって"
               "中身が無い★＝モンハンライズが止まっていた形）★",
        "file": "scripts/model_code_lookup.py",
        "before": "        if expected_maker:\n"
                  "            _mc_fail = maker_state(",
        "after": "        if False:\n"
                 "            _mc_fail = maker_state(",
        "run": ["scripts/model_code_lookup.py"],
        "issues": [675],
    },
    {
        "why": "★同定に、取ってきた本文を渡さない（別々に取る）"
               "（★分類した本文と、材料にする本文が別物になる＝"
               "2AIが決めた控えが永久に効かない★）★",
        "file": "scripts/add_machine_run.py",
        "before": "                        page=_pages.get(u)) for u in got[\"urls\"]]",
        "after": "                        ) for u in got[\"urls\"]]",
        "run": ["scripts/add_machine_run.py"],
        "issues": [675],
    },
    # ★★外した壊し方（2026-09-15・台帳#675）★★
    #   「対象の根拠が何件でも通す」＝`_roles.count("target") != 1` を消す壊し方。
    #   ★観測できない★＝隣の守りが先に断る（罠④）。
    #     ・対象が2件 → 2件目のURLは target_url と違うので
    #       「対象と名乗る根拠が target_url と違います」で断る
    #     ・対象が0件 → 「対象ページが根拠に入っていません」で断る
    #   ★件数の検査は、その2つより分かりやすい理由を返すための厚み★。
    #   ★黙って消さずに理由を残す★＝緑にするために消したのではない。
    # ─── 2026-09-15・名鑑が足りなくても止めない（台帳#674） ──────────
    {
        "why": "★名鑑が1件しかないときの打ち切りを戻す"
               "（★読める1件も読まず、2AIへの問いも作られず、"
               "2AIが確定させた値の合流にも届かない★）★",
        "file": "scripts/add_machine_run.py",
        "before": ('                    "DMM単独の例外は使いませんでした: "'
                   ' + _other_why_here[:120])' + chr(10)
                   + '            # ★★ここで返さない★★'),
        "after": ('                    "DMM単独の例外は使いませんでした: "'
                  ' + _other_why_here[:120])' + chr(10)
                  + '            return got' + chr(10)
                  + '            # ★★ここで返さない★★'),
        "run": ["scripts/add_machine_run.py"],
        "issues": [674],
    },
    {
        "why": "★「名鑑が2件そろっていない」を、また公開を止める理由に戻す"
               "（★同定に何の問題も無いのに、2AIが値を確定させても"
               "その機種は永久に記事にならない★）★",
        "file": "scripts/add_machine_run.py",
        "before": '    "既に登録されている疑い",          # 同じ機種を二重に作らない',
        "after": ('    "既に登録されている疑い",          # 同じ機種を二重に作らない'
                  + chr(10) + '    "2件以上",'),
        "run": ["scripts/add_machine_run.py"],
        "issues": [674],
    },
    # ─── 2026-09-18・「既定は2AI」へ切り替えた（運営者の方針） ────────
    #   ★止める理由の名簿から、機械が意味を判定していたものを全部外した★。
    #   ここは「外したものが、こっそり戻っていないか」を見る壊し方。
    {
        "why": "★「転載の疑い」を、また公開を止める理由に戻す"
               "（★同じ一次情報を引いているだけの名鑑で、機種まるごと止まる★）★",
        "file": "scripts/add_machine_run.py",
        "before": '    "既に登録されている疑い",          # 同じ機種を二重に作らない',
        "after": ('    "既に登録されている疑い",          # 同じ機種を二重に作らない'
                  + chr(10) + '    "転載の疑い",'),
        "run": ["scripts/add_machine_run.py"],
        "issues": [674],
    },
    {
        "why": "★「読めなかった出典がある」を、止めるときだけ聞く形に戻す"
               "（★止める理由の名簿から外した項目では、いちばん読めていない"
               "機種で問いが1つも出なくなる＝聞かれないので永久に解けない★）★",
        "file": "scripts/grow_machine.py",
        "before": ('    for _q in _ba.unresolved_questions(' + chr(10)
                   + '            got.get("problems") or [],' + chr(10)
                   + '            got.get("all_urls") or got.get("urls"),'
                   + chr(10)
                   + '            complete=bool(got.get("all_urls_complete"))):'
                   + chr(10)
                   + '        out["questions"].append({"text": str(_q),'
                   + chr(10)
                   + '                                 "kind": "grow_unresolved",'
                   + chr(10)
                   + '                                 "slug": slug})' + chr(10)
                   + '    blk = _amr.blocking_problems('
                     'got.get("problems") or [])'),
        "after": ('    blk = _amr.blocking_problems('
                  'got.get("problems") or [])'),
        "run": ["scripts/grow_machine.py"],
        "issues": [674],
    },
    # ─── 2026-09-18・狙い目の線（チェッカー）を2AIが決めて書く ─────────
    #   ★実測★＝新台経路の16機種は1件も線を持っていなかった＝
    #   看板である狙い目チェッカーが、自動で作った機種では動いていなかった。
    {
        "why": "★狙い目の線を聞く配線を外す"
               "（★線が空のまま誰にも聞かれず、読者の画面に狙い目が出ない★）★",
        "file": "scripts/grow_machine.py",
        "before": ('    for _q in _ckv.target_line_questions(cur):' + chr(10)
                   + '        out.append({"text": str(_q), '
                     '"kind": "grow_checker", "slug": slug})'),
        "after": "    pass",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★狙い目の線の問いを、「検索に載っていない機種だけ」の枠へ入れる"
               "（★載った瞬間に聞かれなくなり、線が空のまま固定される★）★",
        "file": "scripts/grow_machine.py",
        "before": '    if pd.get("indexable"):\n        return out',
        "after": '    if pd.get("indexable"):\n        return []',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★記事に書かれていない天井でも受け取る"
               "（★2AIが天井そのものを作れてしまう＝裏付けの無い数値が"
               "読者の道具に入る★）★",
        "file": "scripts/checker_verdict.py",
        "before": "            elif ce not in nums:",
        "after": "            elif False:",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★浅い→深いの順を見ない"
               "（★様子見のほうが狙い目より深い、という逆さまの線が通る★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if order != sorted(order):",
        "after": "        if False:",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★転載の疑いがある組を、票と材料から外さない"
               "（★同じ誤りを写した2ページが「独立した2出典」として通る★"
               "＝2026-09-18・Codexの指摘で塞いだ）★",
        "file": "scripts/add_machine_run.py",
        "before": "    if not drop_hosts:\n        return out",
        "after": "    if True:\n        return out",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★転載を1票にまとめる配線を、材料集めの本体から外す"
               "（★関数だけの試験は、呼び出し行を消しても緑のまま＝罠③★）★",
        "file": "scripts/add_machine_run.py",
        "before": '    got["urls"] = _mrg["urls"]\n    looks = _mrg["looks"]',
        "after": "    pass",
        "run": ["scripts/add_machine_run.py"],
    },
    # ─── 2026-09-21・投稿欄の見張りを掃除側へ移し、作りの指紋を作った ───
    #   （運営者の判断＝作り直す。台帳#662/#669）
    {
        "why": "★未知の箱を足されても、2AIの免除を効かせる"
               "（★逐語は残したまま読者の数値が材料へ混ざる★"
               "＝Codexが求めた回帰試験そのもの）★",
        "file": "scripts/page_reading.py",
        "before": "        if _want_sig != _now.get(\"structure_sha256\"):",
        "after": "        if False:",
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★作りの指紋を持たない控えも受け取る"
               "（★箱を足されても失効しない控えができる★）★",
        "file": "scripts/page_reading.py",
        "before": ('        if not str(rec.get("waiver_structure_sha256") '
                   'or "").strip():'),
        "after": "        if False:",
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★作りの指紋に、属性の値まで入れる"
               "（★csrf-token が毎回変わるので、2AIの答えが数秒で失効する★）★",
        "file": "scripts/user_area.py",
        "before": ("            self.rows.append("
                   "f\"{depth}|{tag}|{cls}|{d.get('id') or ''}\"" + ")"),
        "after": ("            self.rows.append("
                  "f\"{depth}|{tag}|{cls}|{sorted(d.items())}\"" + ")"),
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★掃除のあとの見張りを、掃除する場所から外す"
               "（★生HTMLを直接掃除する3経路が、一度も見張りを通らなくなる★）★",
        "file": "scripts/user_area.py",
        "before": "    hint = looks_like_user_area(cleaned or \"\")",
        "after": "    hint = []",
        "run": ["scripts/user_area.py", "scripts/maker_identity_cache.py"],
    },
    # ─── 2026-09-21・秘密の見張りの報告を2つに分けた（運営者の判断）───
    {
        "why": "★「読めなかっただけ」のものを『秘密パターン検知』として数える"
               "（★実測30件が全部これで、本物の警告が埋もれる★）★",
        "file": "scripts/backup_guard.py",
        "before": ('    secret = [(r, f) for r, f in fresh' + chr(10)
                   + '              if not all(_is_unverifiable(x) '
                     'for x in f)]'),
        "after": "    secret = list(fresh)",
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★読めなかっただけなら緑にする"
               "（★確かめられない＝安全ではない。2026-09-04に一度緩めて"
               "自分で5通りの穴を作った★）★",
        "file": "scripts/backup_guard.py",
        "before": "    if fresh:\n        return 1",
        "after": "    if secret:\n        return 1",
        "run": ["scripts/backup_guard.py"],
    },
    # ─── 2026-09-21・無人の日は壊し方の仕組みへ「足す」だけ（運営者の判断A）───
    {
        "why": "★無人の日でも、壊し方の行を消せるようにする"
               "（★自己修正で既存の守りを外せてしまう★）★",
        "file": "scripts/pre_push_check.py",
        "before": ('    gone = [x for x in str(diff).splitlines()' + chr(10)
                   + '            if x.startswith("-") '
                     'and not x.startswith("---")]'),
        "after": "    gone = []",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★差分を読めなくても通す"
               "（★足すだけか確かめられないのに素通りする★）★",
        "file": "scripts/pre_push_check.py",
        "before": "    if diff is None:",
        "after": "    if False:",
        "run": ["scripts/pre_push_check.py"],
    },
    # ─── 2026-09-20・関所に「GitHubと同じ条件でも試験を通す」を足した ───
    {
        "why": "★GitHubと同じ条件の試験で落ちても、pushを止めない"
               "（★2026-09-18に実際にCIを2回赤くした型が、そのまま通る★）★",
        "file": "scripts/pre_push_check.py",
        "before": '            ng.append("GitHubと同じ条件の試験")',
        "after": "            pass",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★控えを作らずにGitHubと同じ条件の試験を流す"
               "（★「控えが無い」で全部落ちる＝毎回止まって使いものにならない★）★",
        "file": "scripts/pre_push_check.py",
        "before": ('    run([sys.executable, os.path.join(BASE, "scripts", '
                   '"confirmed_values.py"),' + chr(10)
                   + '         "--init"], env)'),
        "after": "    pass",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★本番の控えを見せたまま試験する"
               "（★GitHubとの違いを再現しないので、この関所が何も見つけない★）★",
        "file": "scripts/pre_push_check.py",
        # ★向け直しを外すだけ★＝子は本番の控えをそのまま見る。
        #   （置き場の名前をここに書くと、監査38が「使っているのに
        #     読み込んでいない」と誤検知する）
        "before": '    env = dict(os.environ, UCHIDOKORO_DOCS=docs,',
        "after": "    env = dict(os.environ,",
        "run": ["scripts/pre_push_check.py"],
    },
    # ─── 2026-09-20・単独確認の条件を「確かめられなかった相手だけ」へ（C案）───
    {
        "why": "★読めなかった発行元がいても止めない"
               "（★食い違いを確かめられないまま1社の値を載せる★）★",
        "file": "scripts/adoption_basis.py",
        "before": ('        bad = {str(x).strip().lower() '
                   'for x in (unread or ()) if str(x).strip()}'),
        "after": "        bad = set()",
        "run": ["scripts/adoption_basis.py"],
    },
    {
        "why": "★控えに在るのに索引へ出ていない発行元を見ない"
               "（★取りに行っていない相手との食い違いを見逃す・台帳#468★）★",
        "file": "scripts/adoption_basis.py",
        "before": "        others += [u for k, u in cached.items() if k not in idx]",
        "after": "        others += []",
        "run": ["scripts/adoption_basis.py"],
    },
    {
        "why": "★読めたかを渡されなくても、ゆるいほうで判定する"
               "（★呼ぶ側が持っていないのに、止めない側へ倒す★）★",
        "file": "scripts/adoption_basis.py",
        "before": "    if unread is None:",
        "after": "    if False:",
        "run": ["scripts/adoption_basis.py"],
    },
    {
        "why": "★材料を読む直前の数え直しをやめる"
               "（★同定・メーカー照合・転載照合で外れた分が反映されず、"
               "古い値のまま採否を決める★）★",
        "file": "scripts/add_machine_run.py",
        "before": ('        _o2, _w2 = _ab.other_sources_known('
                   'slug, got["urls"],' + chr(10)
                   + '                                           '
                     'unread=got.get("unread"))'),
        # ★壊した跡に元の文字を残さない★（罠⑧＝飾りだけ壊しても意味がない。
        #   配線の検査は文字で見るので、コメントに残すと素通りする）
        "after": "        _o2, _w2 = (_other, _other_why)",
        "run": ["scripts/add_machine_run.py"],
    },
    # ─── 2026-09-18・Codexの2回目の指摘を直したぶん ─────────────────
    {
        "why": "★見出し付きの天井（ceiling#bonus / #cz）を読まない"
               "（★天井を2つ以上記録してある機種が「天井0件」で拒否され、"
               "永久に狙い目の線を決められない★＝実測 ssb1）★",
        "file": "scripts/checker_verdict.py",
        "before": '        if _cv is None or _cv.base_field(_key) != "ceiling":',
        "after": '        if _cv is None or _key != "ceiling":',
        "run": ["scripts/checker_verdict.py"],
    },
    # ─── 2026-12-08・設定変更後の天井をチェッカーの天井として読む（dmm_5096） ──
    {
        "why": "★設定変更後の天井（reset# の CEILING_SHORTENED）を読まない"
               "（★2AIが確定してもリセット後の欄へ天井を書けず、"
               "リセット後を選ぶとゲーム数別の早見表が消える★＝dmm_5096 ほか新台4機種）★",
        "file": "scripts/checker_verdict.py",
        "before": '            if _cv is None or _cv.base_field(_key) != "reset":',
        "after": '            if True:',
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★G数でない天井（pt・周期）も混ぜる"
               "（★1000pt が「1000G の天井」として通り、"
               "そこまで深い狙い目の線が入る★）★",
        "file": "scripts/checker_verdict.py",
        "before": ('        if (str(c.get("kind") or ""), str(c.get("unit") or "")) '
                   '!= ("GAME" if unit == "G" else "POINT", unit):'),
        "after": "        if False:",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★天井が複数ある機種で、欄の天井を書かない決定を通す"
               "（★いちばん深いところで抑えると、浅い欄に深い線が入る★"
               "＝Codexの3回目・実データ ssb1 は 899G と 560G）★",
        "file": "scripts/checker_verdict.py",
        "before": ('        if "ceiling" not in md and eff is None '
                   "and len(nums) >= 2:"),
        "after": "        if False:",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★同じ出どころかの問いで、独立取材の手がかりも聞く"
               "（★台帳の本文は「その答えは採りません」なので、"
               "受け取る側に正反対の指示が同時に届く★＝Codexの3回目）★",
        "file": "scripts/add_machine_run.py",
        "before": ('                     "★『別々に取材しただけ』という答えは'
                   '採りません★＝"' + chr(10)
                   + '                     "実測では、独立した名鑑どうしの'
                     '一致率は0%です"),'),
        "after": ('                     "★別々に取材した結果がたまたま似ている'
                  'だけなら、"' + chr(10)
                  + '                     "そう判断した手がかりを逐語で'
                    '挙げてください★"),'),
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★G数・まいる以外の機種（pt・周期）でも狙い目の線を受け取る"
               "（★天井の読み取りはその単位だけなので、単位の違う線が入る★）★",
        "file": "scripts/checker_verdict.py",
        "before": '    if _unit not in UNITS_OK:',
        "after": "    if False:",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★欄ごとの天井を見ず、全部の天井の最大値だけで見る"
               "（★浅い欄に深い線が入り、書いたあとは good がその欄の"
               "天井を超えたチェッカーになる★＝Codexの2回目の指摘）★",
        "file": "scripts/checker_verdict.py",
        "before": ('        eff = _int(md.get("ceiling")) if "ceiling" in md '
                   'else mode_ceiling(m, key)'),
        "after": ('        eff = _int(md.get("ceiling")) if "ceiling" in md '
                  "else None"),
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★同じ出どころかの問いを、メーカー表記の問いに相乗りさせる"
               "（★台帳の本文が違う置き場へ案内し、答える側が質問文どおりに"
               "動けない★＝Codexの2回目の指摘）★",
        "file": "scripts/add_machine_run.py",
        "before": '    elif code == "ASK_2AI_LINEAGE":',
        "after": "    elif False:",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★同じ出どころかの問いを、新台の出口で捨てる"
               "（★問いが台帳にも画面にも出ず、誰にも届かない★）★",
        "file": "scripts/add_machine_run.py",
        "before": ('    out["lineage_questions"] = '
                   'list(got.get("lineage_questions") or [])'),
        "after": '    out["lineage_questions"] = []',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★天井の上限を、確かめた値ではなく最大値にする"
               "（★`ceiling` を書かなければ検査が走らない、という抜け道★"
               "＝2026-09-18・Codexの指摘で塞いだ）★",
        "file": "scripts/checker_verdict.py",
        "before": "    cap = max(nums)",
        "after": "    cap = MAX_VALUE",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★確かめた天井に、記事の全文から拾った数字を混ぜる"
               "（★slugの機種番号・導入年・確率の分母まで天井として通る★"
               "＝2026-09-18・Codexが実データで指摘）★",
        "file": "scripts/checker_verdict.py",
        "before": ('            if isinstance(conf, dict) and '
                   '(n := _lead_int(conf.get("ceiling"))):' + chr(10)
                   + "                out.add(n)" + chr(10)
                   + "    return out"),
        "after": ('            if isinstance(conf, dict) and '
                  '(n := _lead_int(conf.get("ceiling"))):' + chr(10)
                  + "                out.add(n)" + chr(10)
                  + '    _p = os.path.join(DETAILS, f"{slug}.json")' + chr(10)
                  + "    if os.path.exists(_p):" + chr(10)
                  + "        _b = json.dumps(_sj.read_json(_p, expect=dict), "
                    "ensure_ascii=False)" + chr(10)
                  + '        out |= {int(x) for x in re.findall(r"\\d{2,5}", _b)'
                    " if int(x) <= MAX_VALUE}" + chr(10)
                  + "    return out"),
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★判断者の契約を、この場で決め打ちにする"
               "（★片方のAIだけで狙い目を決められる★）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if _cv.judges_pair(sorted(who)) is None:\n        ng.append(\"判断者に",
        "after": "    if \"claude\" not in who:\n        ng.append(\"判断者に",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★読者に別の機種が出るもの（パチンコ機）まで止めなくする"
               "（★外しすぎの側★＝2AIへ回す判断と、誤同定の被害が"
               "大きいものを取り違えていないかを見る）★",
        "file": "scripts/add_machine_run.py",
        "before": ('    "パチスロのページに見えません",'
                   '         # パチンコ機をパチスロとして出さない'),
        "after": ('    # "パチスロのページに見えません",'
                  '       # パチンコ機をパチスロとして出さない'),
        "run": ["scripts/add_machine_run.py"],
        "issues": [674],
    },
    {
        "why": "★取れないページで1件に減ったときの打ち切りを戻す"
               "（★2件見つかっても、途中で減れば同じ所で黙って終わる★）★",
        "file": "scripts/add_machine_run.py",
        "before": ('                "（取れない・転送されるページを除いた結果）")'
                   + chr(10) + "            # ★止めない★"),
        "after": ('                "（取れない・転送されるページを除いた結果）")'
                  + chr(10) + "            return got"
                  + chr(10) + "            # ★止めない★"),
        "run": ["scripts/add_machine_run.py"],
        "issues": [674],
    },
    {
        "why": "★メーカー欄の照合で1件に減ったときの打ち切りを戻す"
               "（★モンハンライズが実際にここで止まっていた★）★",
        "file": "scripts/add_machine_run.py",
        "before": ('                "（2件以上が要る・メーカー欄の照合で除いた結果）")'
                   + chr(10) + "            # ★止めない★"),
        "after": ('                "（2件以上が要る・メーカー欄の照合で除いた結果）")'
                  + chr(10) + "            return got"
                  + chr(10) + "            # ★止めない★"),
        "run": ["scripts/add_machine_run.py"],
        "issues": [674],
    },
    {
        "why": "★転載照合で取れずに1件へ減ったときの打ち切りを戻す★",
        "file": "scripts/add_machine_run.py",
        "before": ('                "（2件以上が要る・転載照合で取得できないページを除いた結果）")'
                   + chr(10) + "            # ★止めない★"),
        "after": ('                "（2件以上が要る・転載照合で取得できないページを除いた結果）")'
                  + chr(10) + "            return got"
                  + chr(10) + "            # ★止めない★"),
        "run": ["scripts/add_machine_run.py"],
        "issues": [674],
    },
    {
        "why": "★控えを読めないことに符丁を付けない（付ける側を壊す）"
               "（★止める側は符丁で探すので、付けなければ素通りする★"
               "＝CodexのP1。止まる試験を `gather` ごと偽物にすると"
               "この壊し方は捕まらない）★",
        "file": "scripts/add_machine_run.py",
        "before": '            f"{MAKER_CACHE_UNREADABLE}メーカー照合の控えを読めません"',
        "after": '            f"メーカー照合の控えを読めません"',
        "run": ["scripts/add_machine_run.py"],
        "issues": [674],
    },
    {
        "why": "★メーカー照合の控えを読めないときの関門を外す"
               "（★件数で止めるのをやめた瞬間、控えを読めないまま"
               "2AIの確定値だけで公開できるようになる★＝CodexのP0）★",
        "file": "scripts/add_machine_run.py",
        "before": ("    MAKER_CACHE_UNREADABLE,"
                   "            # 2AIが「使わない」と決めた控えが読めない"),
        "after": ("    # MAKER_CACHE_UNREADABLE,"
                  "          # 2AIが「使わない」と決めた控えが読めない"),
        "run": ["scripts/add_machine_run.py"],
        "issues": [674],
    },
    # ─── 2026-09-15・材料なしで即終了をやめた（台帳#669） ──────────
    # ★★外した壊し方（2026-09-15・台帳#674）★★
    #   「材料の入れ物を『無い』に戻す」＝ _gather の初期値を None にする壊し方。
    #   ★観測できなくなった★＝同じ日に打ち切り4か所を全部やめたので、
    #   _gather は必ず読み取り器まで進んで material を入れ直す。
    #   ＝初期値を何にしても外から見える違いが無い。
    #   ★守り自体は残してある★（あとで早く返る道を足したときの受け皿）。
    #   ★いま効いている守りは呼ぶ側の normalize_material★で、
    #   そちらの壊し方（使う側での形の保証を外す）は登録してある。
    #   ★黙って消さずにここへ理由を残す★＝緑にするために消したのではない。
    {
        "why": "★使う側での形の保証を外す"
               "（呼ぶ側が形を欠いたまま渡すと、処理の途中で落ちる）★",
        "file": "scripts/add_machine_run.py",
        "before": "    mat = normalize_material(got.get(\"material\"))",
        "after": '    mat = got["material"]',
        "run": ["scripts/add_machine_run.py"],
        "issues": [669],
    },
    {
        "why": "★形の保証を『無いときだけ』に戻す"
               "（★部分的な辞書は truthy なので素通りし、あとで落ちる★"
               "＝Codexの指摘）★",
        "file": "scripts/add_machine_run.py",
        "before": "    base = empty_material()\n    if isinstance(mat, dict):",
        "after": "    base = empty_material()\n    if False:",
        "run": ["scripts/add_machine_run.py"],
        "issues": [669],
    },
    {
        "why": "★箱の中まで直さない（浅く見るだけに戻す）"
               "（★{\"resets\": {\"adopted\": {}}} が素通りし、"
               "合流でその項目だけ落ちて値が入らない★＝CodexのP2）★",
        "file": "scripts/add_machine_run.py",
        "before": '                if not isinstance(base[_key].get(_inner), list):',
        "after": "                if False:",
        "run": ["scripts/add_machine_run.py"],
        "issues": [669],
    },
    {
        "why": "★モジュールの箱を、比較器と違う形（辞書）で用意する"
               "（★確定値の合流は並びに足す作りなので、"
               "リセット・ゲーム性の確定値がある機種でそこだけ落ち、"
               "その値が永久に入らない★＝Codexの指摘）★",
        "file": "scripts/add_machine_run.py",
        "before": '        mat.setdefault(_key, {"adopted": [], "need_third": []})',
        "after": '        mat.setdefault(_key, {"adopted": {}, "need_third": {}})',
        "run": ["scripts/add_machine_run.py"],
        "issues": [669],
    },
    {
        "why": "★2AIの確定値を合流させる所へ行かせない"
               "（★材料が1件も読めない機種＝いちばん助けが要る機種で、"
               "2AIの答えが使われない★＝この直しの目的そのもの）★",
        "file": "scripts/add_machine_run.py",
        "before": '        _added = _cv.merge_into(mat, out["slug"], skip=_rv_gone, rows=_rvd.get("rows"))',
        "after": "        _added = []",
        "run": ["scripts/add_machine_run.py"],
        "issues": [669],
    },
    # ─── 2026-09-14・2AIの答えの鍵（台帳#662） ─────────────────────
    {
        "why": "★2AIの答えを、ページ全体の指紋で鍵にする"
               "（DMMは取るたびに csrf-token が変わるので、"
               "★2AIが正しく判断しても二度と使えない★＝"
               "クチコミが1〜2件付いた新台が出典ごと止まる）★",
        "file": "scripts/page_reading.py",
        "before": '        for q in (rec.get("quotes") or []):',
        "after": ('        if str(rec.get("raw_sha256")) != _rf.sha256(raw):' + chr(10)
                  + '            return False, "ページが変わっています"' + chr(10)
                  + '        for q in (rec.get("quotes") or []):'),
        "run": ["scripts/page_reading.py"],
        "issues": [662],
    },
    {
        "why": "★そう判断した手がかりの逐語を、いまのページで確かめない"
               "（★全体の指紋を外したあと、ここが唯一の『ページが変わった』の検査★）★",
        "file": "scripts/page_reading.py",
        "before": '            if str(q) not in str(raw or ""):',
        "after": "            if False:",
        "run": ["scripts/page_reading.py"],
        "issues": [662],
    },
    # ─── 2026-09-13・試験が本番のログを埋める（台帳#655） ──────────
    {
        "why": "★記録の行き先を環境変数で移せなくする"
               "（守りを壊して確かめる道具が子へ渡す一時の行き先が効かず、"
               "★壊した回に本番の記録へ実際に書かれる★。Codexの指摘）★",
        "file": _PATHS_PY,
        "before": 'LOGS = os.environ.get("UCHIDOKORO_LOGS") or os.path.join(DOCS, "logs")',
        "after": 'LOGS = os.path.join(DOCS, "logs")',
        "run": [_PATHS_PY],
        "issues": [655],
    },
    {
        "why": "★下見の作業置き場を環境変数で移せなくする"
               "（完走の印はログとは別の場所なので、ここが効かないと"
               "★壊した回に本番の印を潰す★・実害あり）★",
        "file": _PATHS_PY,
        "before": 'RESEARCH = os.environ.get("UCHIDOKORO_RESEARCH") or os.path.join(',
        "after": "RESEARCH = os.path.join(",
        "run": [_PATHS_PY],
        "issues": [655],
    },
    {
        "why": "★試験のときも本番の完走マーカーを書き換える（下見）"
               "（★ログとは置き場が違うので、記録の行き先を移しても守れない★。"
               "停止済みタスクの最後の記録を試験の CRASHED で潰した・実害あり）★",
        "file": "scripts/shadow_codex.py",
        "before": ("    if _selftest_argv():" + chr(10)
                   + "        print(\"★試験なので、完走マーカーは"
                     "書き換えません★\""),
        "after": ("    if False:" + chr(10)
                  + "        print(\"★試験なので、完走マーカーは"
                    "書き換えません★\""),
        "run": ["scripts/shadow_codex.py"],
        "issues": [655],
    },
    {
        "why": "★空の場所を『いまの場所の下』と答える"
               "（realpath(\"\") は現在位置になるので、何も渡していないのに"
               "『下にある』と答えていた。Codexの指摘）★",
        "file": "scripts/selftest_log_guard.py",
        "before": '    if not str(path or \"\").strip() or not str(root or \"\").strip():',
        "after": "    if False:",
        "run": ["scripts/selftest_log_guard.py"],
        "issues": [655],
    },
    {
        "why": "★『根の下か』を文字の前方一致で見る"
               "（<根>_outside のような隣まで『下にある』と答えるので、"
               "本番のログへ向けたままでも試験が通る。Codexの指摘）★",
        "file": "scripts/selftest_log_guard.py",
        "before": "        return os.path.commonpath([p, r]) == r",
        "after": "        return p.startswith(r)",
        "run": ["scripts/selftest_log_guard.py"],
        "issues": [655],
    },
    {
        "why": "★試験の途中で落ちたときに、本番の記録へ書く（下見）"
               "（★向け直しは試験を抜けた時点で戻る★ので、"
               "当日ログ・異常終了ログ・完走マーカーのCRASHEDが本番に残り、"
               "番兵が削除済みのタスクの異常として知らせる。Codexの指摘）★",
        "file": "scripts/shadow_codex.py",
        "before": ("    if _selftest_argv():" + chr(10)
                   + "        print(\"★試験の途中で落ちました"
                     "（本番の記録には書きません）★\")"),
        "after": ("    if False:" + chr(10)
                  + "        print(\"★試験の途中で落ちました"
                    "（本番の記録には書きません）★\")"),
        "run": ["scripts/shadow_codex.py"],
        "issues": [655],
    },
    {
        "why": "★試験が終わっても、記録を止めた印を戻さない"
               "（別のコードから試験を呼んだあと、本番の記録がずっと止まる。"
               "★別プロセスで動かす試験では見つからない★＝Codexの指摘）★",
        "file": "scripts/selftest_log_guard.py",
        "before": "        mod_globals[flag] = keep",
        "after": "        pass",
        "run": ["scripts/selftest_log_guard.py"],
        "issues": [655],
    },
    {
        "why": "★試験が終わっても、記録の行き先を戻さない（同上・向け直す側）★",
        "file": "scripts/selftest_log_guard.py",
        "before": "        mod_globals[attr] = keep",
        "after": "        pass",
        "run": ["scripts/selftest_log_guard.py"],
        "issues": [655],
    },
    {
        "why": "★始める前の既定値を、いつも『書く側だった』と控える"
               "（既定を壊されても気づけなくなる）★",
        "file": "scripts/selftest_log_guard.py",
        "before": "    mod_globals[default_flag] = (keep is False)",
        "after": "    mod_globals[default_flag] = True",
        "run": ["scripts/selftest_log_guard.py"],
        "issues": [655],
    },
    {
        "why": "★既定を「試験中」にする（担当の記録）"
               "＝本番でも一切ログに書かない。"
               "★2026-09-09にここを直したとき、この検査が抜けていた★",
        "file": "scripts/task_guard.py",
        "before": "_IN_SELFTEST = False",
        "after": "_IN_SELFTEST = True",
        "run": ["scripts/task_guard.py"],
        "issues": [655],
    },
    {
        "why": "★（下見も）試験の記録を本番の行き先へ戻す"
               "（1回の試験で当日のログが新しく作られていた・Codexの指摘）★",
        "file": "scripts/shadow_codex.py",
        "before": '            "LOG_DIR", Path(_tmp_log) / "logs")',
        "after": '            "LOG_DIR", LOG_DIR)',
        "run": ["scripts/shadow_codex.py"],
        "issues": [655],
    },
    {
        "why": "★既定を「試験中」にする（新台タスク）"
               "＝本番でも一切ログに書かなくなる。"
               "★試験は自分で置き直すので、両方向の試験だけでは気づけない★（Codexの指摘）",
        "file": "scripts/add_machine_run.py",
        "before": "_IN_SELFTEST = False",
        "after": "_IN_SELFTEST = True",
        "run": ["scripts/add_machine_run.py"],
        "issues": [655],
    },
    {
        "why": "★既定を「試験中」にする（裏取りの検査）＝本番でも一切ログに書かない★",
        "file": "scripts/verify_claims.py",
        "before": "_IN_SELFTEST = False",
        "after": "_IN_SELFTEST = True",
        "run": ["scripts/verify_claims.py"],
        "issues": [655],
    },
    {
        "why": "★既定を「試験中」にする（ロック）＝本番でも一切ログに書かない★",
        "file": "scripts/task_lock.py",
        "before": "_IN_SELFTEST = False",
        "after": "_IN_SELFTEST = True",
        "run": ["scripts/task_lock.py"],
        "issues": [655],
    },
    {
        "why": "★（ロックも）試験の最中に本番のログへ書く"
               "（1回の試験で29行増えていた）★",
        "file": "scripts/task_lock.py",
        "before": "    if _IN_SELFTEST:",
        "after": "    if False:",
        "run": ["scripts/task_lock.py"],
        "issues": [655],
    },
    {
        "why": "★（ロックも）本番でログに書かない"
               "（ロック事故が起きても、翌朝たどる手だてが無くなる）★",
        "file": "scripts/task_lock.py",
        "before": "    _log_write(line)",
        "after": "    return",
        "run": ["scripts/task_lock.py"],
        "issues": [655],
    },
    {
        "why": "★（秘密の見張りも）試験の記録を本番の行き先へ戻す"
               "（1回の試験で119行増え、そのファイルは既に28万行あった）★",
        "file": "scripts/backup_guard.py",
        "before": '            "LOG_PATH", os.path.join(_tmp_log, "logs", "backup_guard.log"))',
        "after": '            "LOG_PATH", LOG_PATH)',
        "run": ["scripts/backup_guard.py"],
        "issues": [655],
    },
    {
        "why": "★（秘密の見張りも）本番の記録先を別の場所へ変える"
               "（★向け直しただけで満足すると、本番の記録を殺しても緑になる★）",
        "file": "scripts/backup_guard.py",
        # ★道具の名前を字面で書かない★＝監査38が「取り込まずに使っている」と
        #   読んでしまう（この道具は壊す目印として文字を持っているだけ）。
        "before": ('LOG_PATH = _os_' + 'lp.path.join(_' + 'lp.LOGS, '
                   '"backup_guard.log")'),
        "after": ('LOG_PATH = _os_' + 'lp.path.join(_' + 'lp.LOGS, '
                  '"bg_test.log")'),
        "run": ["scripts/backup_guard.py"],
        "issues": [655],
    },
    {
        "why": "★試験の最中も本番のログに書く"
               "（守りを壊して確かめる道具が何百回も動かすので、当日のログが"
               "試験の書き込みで埋まり、止まった晩の本物の1行が埋もれる）★",
        "file": "scripts/add_machine_run.py",
        "before": "    if _IN_SELFTEST:",
        "after": "    if False:",
        "run": ["scripts/add_machine_run.py"],
        "issues": [655],
    },
    {
        "why": "★本番でもログに書かない"
               "（記録そのものを殺す＝止まった晩に何が起きたか誰にも分からない。"
               "『試験では書かない』だけを確かめると、これが緑で通る）★",
        "file": "scripts/add_machine_run.py",
        "before": '    return _log_write(f"add_machine_{date.today().isoformat()}", msg)',
        "after": "    return True",
        "run": ["scripts/add_machine_run.py"],
        "issues": [655],
    },
    {
        "why": "★（裏取りの検査も）試験の最中に本番のログへ書く"
               "（1回動かすたびに当日のログを1本まるごと作る）★",
        "file": "scripts/verify_claims.py",
        "before": "    if _IN_SELFTEST:",
        "after": "    if False:",
        "run": ["scripts/verify_claims.py"],
        "issues": [655],
    },
    {
        "why": "★（裏取りの検査も）本番でログに書かない"
               "（『試験では書かない』だけを確かめると、記録を殺しても緑になる）★",
        "file": "scripts/verify_claims.py",
        "before": "    _log_write(line)",
        "after": "    return",
        "run": ["scripts/verify_claims.py"],
        "issues": [655],
    },
    # ─── 2026-09-13・引用の錨にする導入日（台帳#657） ──────────────
    # ─── 2026-09-12・題の不一致の救い（台帳#607） ──────────────────
    {
        "why": "★許可証を空にする（採否で「使う」と決めたのに、読取器へ何も渡らず、その機種は材料を1つも読めない）★"
               "／★手作りの許可証で試験していると気づけない接続部分★",
        "file": "scripts/add_machine_run.py",
        "before": '    return {pages[u].text_sha256: _meta.get(u, {"expected": "",',
        "after": '    return {} if True else {pages[u].text_sha256: _meta.get(u, {"expected": "",',
        "run": ["scripts/add_machine_run.py"],
        "issues": [607],
    },
    # ─── 2026-09-12・名鑑のローマ字表記（台帳#608） ────────────────
    {
        "why": "★名鑑がローマ字で書くメーカー名を名簿から外す"
               "（どの社にも当たらず UNKNOWN になり、2AIが合意しても"
               "控えに登録できず、その機種が永久に止まる）★",
        "file": "assets/data/maker-catalogs.json",
        "before": '    "SANYO"\n',
        "after": '    "NOT_SANYO"\n',
        "run": ["scripts/model_code_lookup.py"],
        "issues": [608],
    },
    # ─── 2026-09-12・出典が「調査中」のとき（台帳#649） ─────────────
    {
        "why": "★出典が値を出していない天井も「読めなかった」と言う"
               "（値の無い原文を、毎晩2AIが読み直す作業に送り込まれる）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "        else NOT_PUBLISHED",
        "after": "        else NEEDS_LOOK",
        "run": ["scripts/ceiling_lookup.py"],
        "issues": [649],
    },
    {
        "why": "★見出しの次の行を見ない"
               "（表は見出しと値が別の行なので、値が在るのに"
               "「まだ載っていない」と言い、天井を採り損ねる）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "        near += lines[i:i + 3]",
        "after": "        near += lines[i:i + 1]",
        "run": ["scripts/ceiling_lookup.py"],
        "issues": [649],
    },
    # ─── 2026-09-13・見出しの次の行が「最終更新日」だったとき ──────────
    {
        "why": "★日付の数字を天井の値と数える"
               "（DMMの機種ページは見出しの次が必ず更新日なので、"
               "天井が「調査中」の機種まで毎晩2AIへ送られる）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    near = [ln for ln in near if not _is_update_date_line(ln)]",
        "after": "    near = [ln for ln in near]",
        "run": ["scripts/ceiling_lookup.py"],
    },
    # ─── 2026-09-12・カウンターの注記 ────────────────────────────
    {
        "why": "★注記の書き換えで、文字を足せるようにする"
               "（消すだけの約束が外れ、注記がまた手書きへ戻る）★",
        "file": "scripts/note_text.py",
        "before": "    it = iter(big)\n    return all(ch in it for ch in small)",
        "after": "    return True",
        "run": ["scripts/note_text.py"],
    },
    {
        "why": "★候補（手前帯）の値を「狙い目」と書いていても通す"
               "（バベルは判定900Gに対し注記730G＝160G早く座らせていた）★",
        "file": "scripts/note_text.py",
        "before": "        if caution in nums and good not in nums:",
        "after": "        if False:",
        "run": ["scripts/note_text.py"],
    },
    {
        "why": "★スルー・周期の行の注記を数えない"
               "（画面に出る注記15機種90行が、丸ごと検査の外に戻る）★",
        "file": "scripts/note_text.py",
        "before": "        for axis in (\"suru\", \"cycle\"):",
        "after": "        for axis in ():",
        "run": ["scripts/note_text.py"],
    },
    {
        "why": "★注記を出す枝を1つしか見ない"
               "（土台の注記が、別の交換率では食い違ったまま残る）★",
        "file": "scripts/note_text.py",
        "before": "    return [st for st in states(m) if st[\"holder\"] is holder]",
        "after": "    return [st for st in states(m) if st[\"holder\"] is holder][:1]",
        "run": ["scripts/note_text.py"],
    },
    # ─── 2026-09-12・記事とチェッカーの食い違い（罠㉙を踏んだので作った） ──
    {
        "why": "★記事とチェッカーの差を見ない"
               "（読者が記事どおり座ると、同じページのカウンターが"
               "「まだ手前」と言う食い違いを1件も報告しなくなる）★",
        "file": "scripts/recheck.py",
        "before": "                if got != int(num):",
        "after": "                if False:",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★1行のうち最初の交換率しか見ない"
               "（合っている交換率を先に書けば、後ろの食い違いが隠れる）★"
               "／★この壊し方を捕まえるのは「1つでも食い違えば不合格」だけ★",
        "file": "scripts/recheck.py",
        "before": "            for label, num in _BODY_RATE.findall(line):",
        "after": "            for label, num in _BODY_RATE.findall(line)[:1]:",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★交換率を選べない機種を飛ばす（39件が対象外に戻る）★",
        "file": "scripts/recheck.py",
        "before": "    dflt = _al.default_rate(checker)\n"
                  "    slots = _al.slots(checker)",
        "after": "    dflt = _al.default_rate(checker)\n"
                 "    if not dflt:\n"
                 "        return _result(NOT_APPLICABLE, \"x\", args)\n"
                 "    slots = _al.slots(checker)",
        "run": ["scripts/recheck.py"],
    },
    # ─── 2026-08-30・手で動かした日に仕事が出せなくなる欠陥 ─────────
    {
        "why": "★ロックが読めないとき「手動」に倒す"
               "（分からないのに関所を素通りさせる）★",
        "file": "scripts/task_guard.py",
        "before": "    except Exception:                                        # noqa: BLE001\n        return True\n\n\ndef unattended_code_state",
        "after": "    except Exception:                                        # noqa: BLE001\n        return False\n\n\ndef unattended_code_state",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★その日に無人がいた印を、あとの手動の担当で消せる"
               "（無人が作った未照合コミットまで push できる）★",
        "file": "scripts/task_guard.py",
        "before": '        _d0["had_unattended"] = '
                  'bool(_d0.get("had_unattended")) or _un',
        "after": '        _d0["had_unattended"] = _un',
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★無人かどうかを、担当ごとの記録にしか残さない"
               "（その日に無人がいたかを誰も見なくなる）★",
        "file": "scripts/task_guard.py",
        "before": '        _entry(data, task)["unattended"] = _un\n'
                  '        _d0 = _day(data)',
        "after": '        _d0 = _day(data)',
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★手動だと明示されてもロックを優先する"
               "（手で試した日に仕事が出せなくなる＝本題の欠陥）★",
        "file": "scripts/task_guard.py",
        "before": "        _un = lock_is_live() if scheduled is None "
                  "else bool(scheduled)",
        "after": "        _un = bool(scheduled) or lock_is_live()",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★申告が無いときに手動へ倒す"
               "（古い呼び出しが素通りする・fail-open）★",
        "file": "scripts/task_guard.py",
        "before": "        _un = lock_is_live() if scheduled is None "
                  "else bool(scheduled)",
        "after": "        _un = bool(scheduled)",
        "run": ["scripts/task_guard.py"],
    },
    # ─── 2026-09-16・2AIが決めた書き方の違い（台帳#691）────────────
    {
        "why": "★控えた書き方が、その引用に実在するかを見ない"
               "（★2AIが言うだけで通る＝出典に無い言葉で値を支えられる★）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if not token_in_quote(alt, q):",
        "after": "            if False:",
        "run": ["scripts/confirmed_values.py"],
        "issues": [691],
    },
    {
        "why": "★数が絡むかを、値ぜんたいではなくその字だけで見る"
               "（★天井は 1000 と pt に分かれるので、単位の字だけを"
               "pt → G と控えれば数を含まないまま通る＝"
               "2026-08-09に塞いだ穴がそのまま開く★）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if _measured or _has_number(alt):",
        "after": "            if _has_number(k) or _has_number(alt):",
        "run": ["scripts/confirmed_values.py"],
        "issues": [691],
    },
    {
        "why": "★区切りの「向こう側」を見ずに、いつも数の続きとみなす"
               "（★句読点として使われただけの正常な引用まで断る＝"
               "2AIが正しく決めても記録できない・#691そのものと同じ型★"
               "＝Codexの指摘）★",
        "file": "scripts/confirmed_values.py",
        "before": "    j = i + step\n"
                  "    return 0 <= j < len(q) and q[j].isnumeric()",
        "after": "    return True",
        "run": ["scripts/confirmed_values.py"],
        "issues": [691],
    },
    {
        "why": "★境目を見るのを「まるごと数の形の字」だけに戻す"
               "（★1000G が 11000G に、千ゲーム消化 が 二千ゲーム消化 に"
               "一致する＝出典と違う数を書ける・読者に出る数が変わる★"
               "＝Codexの指摘）★",
        "file": "scripts/confirmed_values.py",
        "before": "        if t[:1].isnumeric() and _num_edge(q, m.start() - 1, -1):",
        "after": "        if _NUMBERISH.match(t) and _num_edge(q, m.start() - 1, -1):",
        "run": ["scripts/confirmed_values.py"],
        "issues": [691],
    },
    {
        "why": "★後ろ側の境目を見ない"
               "（★3.1 が 3.10 に、1000 が 10000 に一致する★）★",
        "file": "scripts/confirmed_values.py",
        "before": "        if t[-1:].isnumeric() and _num_edge(q, m.end(), 1):",
        "after": "        if False and _num_edge(q, m.end(), 1):",
        "run": ["scripts/confirmed_values.py"],
        "issues": [691],
    },
    {
        "why": "★数の判定を『数字の字』だけに戻す"
               "（★千・百・一・Ⅲ・〇 はどれも isdigit() が偽なので、"
               "「千ゲーム消化 → 百ゲーム消化」が書き方の違いとして通る＝"
               "表記ゆれではなく別の数★＝Codexの指摘）★",
        "file": "scripts/confirmed_values.py",
        "before": "    return any(c.isnumeric() for c in str(s or \"\"))",
        "after": "    return any(c.isdigit() for c in str(s or \"\"))",
        "run": ["scripts/confirmed_values.py"],
        "issues": [691],
    },
    {
        "why": "★使われていない控えを確かめない（値が引用にそのまま在る字の"
               "控えを素通りさせる）"
               "（★「控えは全部確かめてある」という約束が崩れ、"
               "あとで値の書き方が変わった日に黙って効き始める★"
               "＝Codexの指摘）★",
        "file": "scripts/confirmed_values.py",
        "before": "            alt = str(v or \"\").strip()",
        "after": "            alt = str(v or \"\").strip()\n"
                 "            if token_in_quote(str(k), q):\n"
                 "                continue",
        "run": ["scripts/confirmed_values.py"],
        "issues": [691],
    },
    {
        "why": "★値の字を、どの出典もそのまま書いていなくてよいことにする"
               "（★全部を控えで埋めれば、2AIが値そのものを作れる★）★",
        "file": "scripts/confirmed_values.py",
        "before": '        ng.append(f"{field}: 値『{token}』を、そのまま書いている出典が"',
        "after": '        pass  # noqa\n        _ = (f"{field}: 値『{token}』を、そのまま書いている出典が"',
        "run": ["scripts/confirmed_values.py"],
        "issues": [691],
    },
    {
        "why": "★同じ意味だと判断した理由を求めない"
               "（★書き方の違いが、理由の無いまま永久に残る★）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if len(str(s.get(\"wording_why\") or \"\").strip())"
                  " < MIN_WORDING_WHY:",
        "after": "            if False:",
        "run": ["scripts/confirmed_values.py"],
        "issues": [691],
    },
    {
        "why": "★読み込み側で、書き方の控えを確かめ直さない"
               "（★控えのファイルを手で書き換えると、一度も検査されずに効く★）★",
        "file": "scripts/confirmed_values.py",
        "before": "        ng += wording_problems(field, toks, src)",
        "after": "        ng += []",
        "run": ["scripts/confirmed_values.py"],
        "issues": [691],
    },
    # ─── 2026-08-26・確定値が検索の濃さに届くか（Codex35回目）────
    {
        "why": "★確定値に根拠を刻まない（第2出典を見つけても検索へ載らない）★",
        "file": "scripts/confirmed_values.py",
        "before": "        if (INDEX_COUNTABLE_FIELDS is None\n"
                  "                or base_field(field) in "
                  "INDEX_COUNTABLE_FIELDS):",
        "after": "        if False:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★系列を数え直さず、出典の数だけで『独立2出典』を名乗る★",
        "file": "scripts/confirmed_values.py",
        "before": "    try:\n        n = _sl.independent(keys)",
        "after": "    try:\n        n = len(rec.get(\"sources\") or [])",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★発行者が分からなくても名乗る（fail-closed が崩れる）★",
        "file": "scripts/confirmed_values.py",
        "before": '        except Exception:                                # noqa: BLE001\n'
                  '            return ""                                    '
                  '# ★分からなければ名乗らない★',
        "after": "        except Exception:                                # noqa: BLE001\n"
                 "            pass",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        # ★2026-08-29に方針が変わった★＝確定値もDMM単独も濃さに数える。
        #   ★壊し方は「数えなくする」側★（運営者の判断を戻す形）。
        "why": "★確定値と単独確認を、検索の濃さに数えなくする★",
        "file": "scripts/page_decision.py",
        "before": 'INDEX_COUNTABLE_BASIS = ("INDEPENDENT_MULTI", '
                  '"SINGLE_NEAR_RELEASE")',
        "after": 'INDEX_COUNTABLE_BASIS = ()',
        "run": ["scripts/page_decision.py", "scripts/adoption_basis.py"],
    },
    {
        "why": "★2AIの印を名乗る行を、控えの照合なしで通す★",
        "file": "scripts/build_new_article.py",
        "before": '            if slug and c.get("_from") == "confirmed_values":',
        "after": '            if False:',
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★箱の行に根拠を刻まない（天井・AT・CZが濃さに届かない）★",
        "file": "scripts/confirmed_values.py",
        "before": '            if "basis" in stamped:\n'
                  '                row["basis"] = stamped["basis"]',
        "after": '            if False:\n'
                 '                row["basis"] = stamped["basis"]',
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-08-26・題の行つきの表（Codex33回目）────────────
    {
        "why": "★spanの位置を残さない（題の行だけか証明できなくなる）★",
        "file": "scripts/html_tables.py",
        "before": '                    self.cur.setdefault("spans", []).append(',
        "after": '                    [].append(',
        "run": ["scripts/spec_lookup.py"],
    },
    {
        "why": "★spanが題セル以外にもある表を通す（列が1つずれる）★",
        "file": "scripts/spec_lookup.py",
        "before": "        if len(spans) != 1:\n            return None",
        "after": "        if False:\n            return None",
        "run": ["scripts/spec_lookup.py"],
    },
    {
        "why": "★題セルの幅と見出しの列数が合わなくても通す★",
        "file": "scripts/spec_lookup.py",
        "before": '        if sp.get("colspan") != len(head):\n            return None',
        "after": "        if False:\n            return None",
        "run": ["scripts/spec_lookup.py"],
    },
    {
        "why": "★データ行の列数がそろっていなくても通す★",
        "file": "scripts/spec_lookup.py",
        "before": "            if len(r) != len(head):\n                return None",
        "after": "            if False:\n                return None",
        "run": ["scripts/spec_lookup.py"],
    },
    {
        "why": "★見出しの先頭が『設定』でなくても読む（順位表まで拾う）★",
        "file": "scripts/spec_lookup.py",
        "before": '    if not head or head[0] != "設定":\n        return None',
        "after": "    if not head:\n        return None",
        "run": ["scripts/spec_lookup.py"],
    },
    {
        "why": "★per_setting でも同じ設定の重複を黙って最初だけ残す★",
        "file": "scripts/spec_lookup.py",
        "before": "                if key in got and got[key] != v:\n"
                  "                    return {}, True",
        "after": "                if False:\n                    return {}, True",
        "run": ["scripts/spec_lookup.py"],
    },
    {
        "why": "★ボーナス確率が採れなくても2AIに聞かない"
               "（その機種は永久に検索へ載らない）★",
        "file": "scripts/build_new_article.py",
        "before": '    if _prof == "BONUS" and not (adopted.get("bonus_prob") or {}).get("value"):',
        "after": "    if False:",
        "run": ["scripts/build_new_article.py"],
    },
    # ─── 2026-08-26・発行の切替点と bonus_prob の残りの守り ────
    {
        "why": "★名乗りを判定書と別に決める（片方だけ v2 になり食い違う）★",
        "file": "scripts/build_new_article.py",
        "before": '        "publication_policy": decision["schema_version"],',
        "after": '        "publication_policy": _pd.SCHEMA,',
        "run": ["scripts/build_new_article.py"],
    },
    # ─── 2026-09-08・天井が2つある機種の見出し（Codexの指摘1） ───
    {
        "why": "★基本情報表だけ区別を落とす"
               "（本文は『ゲーム数天井（AT間）』なのに、ページ上部の表は"
               "『ゲーム数天井 850G』『ゲーム数天井 600G』になり、"
               "読者がどちらの区間か判断できない。"
               "★監査36は本文しか見ないので気づけない★）★",
        "file": "scripts/build_new_article.py",
        "before": "        for c, jp in zip(ceil, _labels):\n"
                  "            # ★液晶ゲーム数／実ゲーム数は基本情報表にも出す★",
        "after": "        for c, jp in zip(ceil, [_ceiling_base(x) for x in ceil]):\n"
                 "            # ★液晶ゲーム数／実ゲーム数は基本情報表にも出す★",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★片方にしか数え方が無くても区別してしまう"
               "（『ゲーム数天井（AT間）』と『ゲーム数天井』に分かれて"
               "監査36を素通りするのに、読者にはどちらか分からない）★",
        "file": "scripts/build_new_article.py",
        "before": "            if all(counts) and len(set(counts)) == len(counts):",
        "after": "            if any(counts) and c.get('counted'):",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★数え方の空白をそろえない"
               "（『AT間』と空白だけの値が両方『値あり・別物』になり、"
               "『ゲーム数天井（　）』が監査36を素通りする。"
               "確定値の counted は任意項目で空白を拒否していない）★",
        "file": "scripts/build_new_article.py",
        "before": '    s = unicodedata.normalize("NFKC", str(c.get("counted") or ""))\n'
                  '    return " ".join(s.split())',
        "after": '    return str(c.get("counted") or "")',
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★発行する版が『置いてよい版か』を確かめない"
               "（作れるのに置けない機種を毎晩作る）★",
        "file": "scripts/build_new_article.py",
        "before": "    if _pd.EMIT_SCHEMA not in _pd.ENABLED_PUBLICATION_SCHEMAS:",
        "after": "    if False:",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★合算がある設定と無い設定の混在を許す"
               "（記事の『列ごと出さない』と食い違う）★",
        "file": "scripts/spec_lookup.py",
        "before": "    if any(_has) and not all(_has):",
        "after": "    if False:",
        "run": ["scripts/spec_lookup.py", "scripts/confirmed_values.py"],
    },
    {
        "why": "★同じ内部列が2つある表も採る（後のセルが黙って上書き）★",
        "file": "scripts/spec_lookup.py",
        "before": "        if len(set(cols.values())) != len(cols):\n"
                  "            continue",
        "after": "        if False:\n            continue",
        "run": ["scripts/spec_lookup.py"],
    },
    {
        "why": "★同じ設定が2行あって値が違っても最初だけ残す★",
        "file": "scripts/spec_lookup.py",
        "before": "                if _st in got and got[_st] != cell:\n"
                  "                    return {}, True",
        "after": "                if False:\n                    return {}, True",
        "run": ["scripts/spec_lookup.py"],
    },
    # ─── 2026-08-26・ボーナス確率（設定×BIG/REG/合算）─────────
    {
        "why": "★形の検査を素通りさせる（壊れた値が記事まで届く）★",
        "file": "scripts/spec_lookup.py",
        "before": '    if not isinstance(value, dict) or not value:\n'
                  '        raise BonusShapeError("ボーナス確率が空でない辞書ではありません")',
        "after": "    return None",
        "run": ["scripts/spec_lookup.py", "scripts/build_new_article.py"],
    },
    # ★外した壊し方（2026-08-26）★＝「必須の列が無い表も採る」。
    #   見出し側の検査は、行ごとの検査と**二重**だった
    #   （片方を消しても結果は同じ＝罠③）。★見出し側を消して1つにした★ので、
    #   行ごとの検査を壊す形は下の「形の検査を素通り」が見ている。
    {
        "why": "★同じページの中の食い違いを見ない（ボーナス確率）★",
        "file": "scripts/spec_lookup.py",
        "before": "            if st in merged and merged[st] != cell:\n"
                  "                conflict = True",
        "after": "            if False:\n                conflict = True",
        "run": ["scripts/spec_lookup.py"],
    },
    {
        "why": "★形の検査を、根拠による除外より後ろへ戻す"
               "（単独確認の壊れた値が素通りする）★",
        "file": "scripts/page_decision.py",
        "before": "    import spec_lookup as _sp_bp\n"
                  "    _sp_bp.validate_bonus_prob_value(v.get(\"value\"))\n"
                  "    if _skip_for_index(v, count_confirmed):\n"
                  "        return []",
        "after": "    if _skip_for_index(v, count_confirmed):\n"
                 "        return []",
        # ★記事づくりにも同じ検査がある★ので、そちらでは助けられてしまう。
        #   claim を数える側を直接たたく試験（page_decision）で見る。
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "★受け口（confirmed_values）が形を確かめない★",
        "file": "scripts/confirmed_values.py",
        "before": "            _sp.validate_bonus_prob_value(value)",
        "after": "            pass",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★記事の表が、採れていない列も出す（未確認のセルを作る）★",
        "file": "scripts/build_new_article.py",
        "before": '        _keys = [k for k in ("big", "reg", "total")\n'
                  '                 if any(k in c for c in _bp["value"].values())]',
        "after": '        _keys = ["big", "reg", "total"]',
        "run": ["scripts/build_new_article.py"],
    },
    # ─── 2026-08-26・Codex29回目で足した守り ───────────────
    {
        "why": "★入口（plan）から区分の判定を外す（凍結と版の食い違いを通す）★",
        "file": "scripts/apply_indexing_policy.py",
        "before": "        _pd.machine_class(m, policy)",
        "after": "        pass",
        "run": ["scripts/apply_indexing_policy.py"],
    },
    {
        "why": "★経路の判定を『既知の版の名簿』に戻す（未知版が旧形式へ落ちる）★",
        "file": "scripts/page_decision.py",
        "before": '    return "publication_policy" in machine',
        "after": '    return machine.get("publication_policy") in SCHEMAS',
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "★監査54から OGP（property=）の読み取りを外す★",
        "file": "scripts/audit_site.py",
        "before": "        metas = list(_hc54.parse(html).meta_contents)",
        "after": "        metas = []",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★監査54の対象を index.html だけに戻す（ポチポチくんを見ない）★",
        "file": "scripts/audit_site.py",
        "before": '    for hf in sorted((base / "machines").glob("*/*.html")):',
        "after": '    for hf in sorted((base / "machines").glob("*/index.html")):',
        "run": ["scripts/audit_site.py"],
    },
    # ★外した壊し方（2026-08-26）★
    #   「経路の判定を v1 限定に戻す」＝`is_auto` を
    #   「鍵があるか」に直した（Codex31回目のP0）ことで、
    #   下の「既知の版の名簿に戻す」と**同じ穴**になった。
    #   ★同じ穴を2通りで数えない★
    {
        "why": "★緊急スイッチを v1 の式で固定する（v2 を v1 の形で上書き）★",
        "file": "scripts/apply_indexing_policy.py",
        "before": '        pd_new = _pd.recompute(pd_old, policy["mode"])',
        "after": '        pd_new = _pd.decide_from_claims('
                  'pd_old["claims"], policy["mode"], pd_old["decided_at"])',
        "run": ["scripts/apply_indexing_policy.py"],
    },
    {
        "why": "★名乗りと中身の版の食い違いを見ない★",
        "file": "scripts/page_decision.py",
        "before": "    if _pdver != pub:",
        "after": "    if False:",
        "run": ["scripts/page_decision.py",
                "scripts/apply_indexing_policy.py"],
    },
    # ★外した壊し方（2026-08-26）★＝「置いてよい版の名簿を広げる」。
    #   解凍して `ENABLED_PUBLICATION_SCHEMAS` と `SCHEMAS` が同じ中身に
    #   なったので、★「知らない版」の検査が先に拾う★＝名簿を広げても
    #   結果が変わらない（罠③＝二重の守り）。
    #   ★名簿の検査そのものは、下の「静かに旧形式扱いにする」が見ている★
    #   （名簿をわざと狭めて試す場所を run に入れてある）。
    {
        "why": "★名簿に無い版を、例外ではなく静かに旧形式扱いにする★",
        "file": "scripts/page_decision.py",
        "before": '    if pub not in ENABLED_PUBLICATION_SCHEMAS:\n'
                  '        raise DecisionError(',
        "after": '    if False:\n'
                 '        raise DecisionError(',
        # ★名簿をわざと狭めて試す場所で見る★（2026-08-26）
        #   ★page_decision の試験だけでは足りない★＝解凍後は
        #   名簿と「読める版」が同じ中身なので、そこでは差が出ない。
        "run": ["scripts/apply_indexing_policy.py",
                "scripts/build_new_article.py"],
    },
    # ★外した壊し方（2026-08-26）★
    #   「発行の試験を『どちらの版でも合格』に戻す」＝
    #   ★これは守り（コード）ではなく**試験の判定式**を緩める操作★。
    #   試験を緩めれば試験は通る。当たり前なので、これを
    #   「守られていない」と数えると道具の判定が濁る。
    #   ★同じ穴は page_decision 側の2件（凍結を外す・例外にしない）で見ている★
    {
        "why": "★ひな型そのものの断り書きを変える（二重管理の食い違い）★",
        "file": "machine.html",
        "before": "このページは確認が取れた項目のみ掲載しています。",
        "after": "このページは出典で確認が取れた項目のみ掲載しています。",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★ひな型との突き合わせを外す★",
        "file": "scripts/publish_new_machine.py",
        "before": "    _tn = check_template_notice(_raw_template)",
        "after": "    _tn = []",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★断り書きの文言を突き合わせない（黙って食い違う）★",
        "file": "scripts/publish_new_machine.py",
        "before": "    ng += check_notice_text(html)",
        "after": "",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★暴走止めを暦日で数える（日をまたぐ夜は2倍通る）★",
        "file": "scripts/task_guard.py",
        "before": "    if now.hour < NIGHT_ROLLOVER_HOUR:\n"
                  "        now = now - timedelta(days=1)",
        "after": "    pass",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★一晩の記録を暦日の入れ物に戻す★",
        "file": "scripts/task_guard.py",
        "before": '            done = _night(data).setdefault("slugs", [])',
        "after": '            done = d.setdefault("unlimited_slugs", [])',
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★どこから採ったかの見張り（54）を黙らせる★",
        "file": "scripts/audit_site.py",
        "before": '    hits = []\n'
                  '    for w in _SOURCE_WORDS:',
        "after": '    hits = []\n'
                 '    for w in ():',
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "★見張り54の例外を、一文ではなくファイルごとに広げる★",
        "file": "scripts/audit_site.py",
        "before": '    for ok in _SOURCE_ALLOWED_SENTENCES:\n'
                  '        t = t.replace(ok, "")',
        "after": '    for ok in _SOURCE_ALLOWED_SENTENCES:\n'
                 '        if ok in t:\n'
                 '            return []',
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "天井の抽出器が根拠を保存し忘れる",
        "file": "scripts/ceiling_lookup.py",
        "before": '            c["basis"] = next(sup["basis"] for k3, v3, sup in _sups\n'
                  '                              if k3 == agreed[0][0])',
        "after": "",
        "run": ["scripts/adoption_basis.py", "scripts/page_decision.py"],
    },
    {
        "why": "基本スペックの抽出器が根拠を保存し忘れる",
        "file": "scripts/spec_lookup.py",
        "before": '                            "basis": _sups[agreed[0][0]]["basis"]}',
        "after": '                            }',
        "run": ["scripts/adoption_basis.py", "scripts/page_decision.py"],
    },
    {
        "why": "検索の数え方を白名簿から黒名簿へ戻す",
        "file": "scripts/page_decision.py",
        "before": '    return str((v or {}).get("basis") or "") '
                  'not in INDEX_COUNTABLE_BASIS \\\n'
                  '        if isinstance(v, dict) else True',
        "after": "    return _from_2ai(v) or _single_source(v)",
        "run": ["scripts/adoption_basis.py"],
    },
    {
        "why": "控えに別の出典があっても無視する",
        "file": "scripts/adoption_basis.py",
        "before": '    if c.get("other_sources_known"):',
        "after": "    if False and c.get(\"other_sources_known\"):",
        "run": ["scripts/adoption_basis.py"],
    },
    {
        "why": "控えが読めないとき「知らない」に倒す",
        "file": "scripts/adoption_basis.py",
        "before": '        return True, f"控えを読めません（{str(e)[:40]}）"',
        "after": '        return False, ""',
        "run": ["scripts/adoption_basis.py"],
    },
    {
        "why": "投稿欄の件数の条件を外す",
        "file": "scripts/user_area.py",
        "before": "    miss_b = [r for r in need_b\n"
                  "              if _required_now(r) and not _find(root, [r])]",
        "after": "    miss_b = [r for r in need_b if not _find(root, [r])]",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "件数の場所を名指しせず、最初の「N件」を拾う",
        "file": "scripts/user_area.py",
        "before": '    where = rule.get("count_in")',
        "after": '    where = None',
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "spec系の検査を飛ばす（壊れた材料が黙って通る）",
        "file": "scripts/page_decision.py",
        "before": '        if isinstance(v, dict) and "value" in v and _bad_value_deep(v["value"]):\n'
                  '            raise DecisionError(f"{key} の値がありません: {v!r}")',
        "after": "",
        "run": ["scripts/page_decision.py"],
    },
    # ★「記事が根拠を名乗らなくなる」「設定別の表が根拠を名乗らない」は外した★（2026-10-14）＝
    #   運営者の判断で読者向けの名乗りそのものを空にしたので、壊しても何も変わらない。
    {
        "why": "根拠のない値を空で流す（読者に断りなしで出る・Codex3回目P0）",
        "file": "scripts/build_new_article.py",
        "before": '    t = str(basis or "")\n'
                  "    if t not in BASIS_SUFFIX:\n"
                  "        raise BuildError(\n"
                  '            f"採用した値に根拠がありません（区分: {basis!r}）／"\n'
                  '            "★根拠の分からない値は記事にしません★"\n'
                  '            "／抽出器が basis を保存し忘れていないか確かめてください")\n'
                  "    return BASIS_SUFFIX[t]",
        "after": '    return BASIS_SUFFIX.get(str(basis or ""), "")',
        "run": ["scripts/adoption_basis.py"],
    },
    {
        "why": "ATの抽出器が根拠を保存し忘れる（Codex3回目・未カバーだった）",
        "file": "scripts/at_spec_lookup.py",
        "before": '            c["basis"] = next(sup["basis"] for v, sup in _sups\n'
                  "                              if v is agreed[0])",
        "after": "",
        "run": ["scripts/adoption_basis.py"],
    },
    {
        "why": "CZの抽出器が根拠を保存し忘れる（Codex3回目・未カバーだった）",
        "file": "scripts/cz_lookup.py",
        "before": '                        "basis": _sup["basis"],',
        "after": "",
        "run": ["scripts/adoption_basis.py"],
    },
    {
        "why": "2AIの印を自己申告で通す（誰でも関所を開けられる・Codex4回目）",
        "file": "scripts/build_new_article.py",
        "before": "    if not slug:\n"
                  "        return False                     "
                  "# ★どの機種の控えを見ればよいか分からない★",
        "after": "    return True",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "ゲーム性・リセットを名簿から外す（Codex4回目・素通りしていた）",
        "file": "scripts/page_decision.py",
        "before": '    "gameplays": ("basis",),          # ゲームの流れ\n'
                  '    "resets": ("basis",),             # 朝一・リセット',
        "after": "",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "2AIだけが答える項目の表示名を引かない（新台追加がKeyErrorで止まる）",
        "file": "scripts/add_machine_run.py",
        "before": "    lab = _cv.AI_ONLY_LABELS.get(k)\n"
                  "    if lab:\n"
                  "        return lab",
        "after": "",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "控えの項目名を照合しない（別項目の控えで通る・Codex5回目）",
        "file": "scripts/build_new_article.py",
        "before": "    rec = (recs or {}).get(field)",
        "after": "    rec = ((recs or {}).get(field)\n"
                 "           or next(iter((recs or {}).values()), None))",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "天井の網羅性を申告だけで信じる（読者を守る一文が消える・Codex5回目）",
        "file": "scripts/build_new_article.py",
        "before": "                     and _confirmed_by_2ai(_cflag, slug, _recs)\n"
                  "                     and ((_cflag or {}).get(\"value\") or {}).get(\n"
                  "                         \"complete\") == \"YES\")",
        "after": "                     )",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "関所が名簿ではなく自前の表を読む（名簿が飾りになる・Codex5回目）",
        "file": "scripts/build_new_article.py",
        "before": "_BASIS_REQUIRED = tuple(_pd.READER_BOXES.items())",
        "after": '_BASIS_REQUIRED = (("adopted", ("basis",)),\n'
                 '                   ("ceilings", ("basis",)),\n'
                 '                   ("at_specs", ("basis",)),\n'
                 '                   ("czs", ("basis", "games_basis",\n'
                 '                            "rate_basis")))',
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "内側の値だけ見て通す（外側に別の表示値を足せる・Codex6回目）",
        "file": "scripts/build_new_article.py",
        "before": '    return _core(val) == got or {"value": val} == got',
        "after": '    return (_core(val) == got or {"value": val} == got\n'
                 '            or val == got.get("value"))',
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "控えを読むとき契約を確かめない（偽の記録が通る・Codex6回目）",
        "file": "scripts/confirmed_values.py",
        "before": "    if strict:\n        bad = []",
        "after": "    if False:\n        bad = []",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "控えが読めなくても新台を作る（2AIの値が抜けた記事が出る・Codex6回目）",
        "file": "scripts/add_machine_run.py",
        "before": ('    "CONFIRMED_VALUES_UNREADABLE",'
                   '     # 2AIの確定値の控えが読めない'),
        "after": ('    # "CONFIRMED_VALUES_UNREADABLE",'
                  '   # 2AIの確定値の控えが読めない'),
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "純増を引用と照合しない（出典に無い数を載せられる・Codex7回目）",
        "file": "scripts/confirmed_values.py",
        "before": '                        "quoted": ("values",)},',
        "after": '                        "quoted": ()},',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "控えが消えても0件として通す（確定値が全部抜けた記事が出る・Codex7回目）",
        "file": "scripts/confirmed_values.py",
        "before": "        if require_exists:",
        "after": "        if False:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "控えの系列を数え直さない（1出典の記録が通る・Codex7回目）",
        "file": "scripts/confirmed_values.py",
        # ★項目ごとの最小値になったので目印を合わせた★（2026-08-27）
        "before": "                _need = min_sources(base)\n"
                  "                if len(got) < _need:",
        "after": "                _need = min_sources(base)\n"
                 "                if False:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "数を部分一致で照合する（13.1の中の3.1が通る・Codex8回目）",
        "file": "scripts/confirmed_values.py",
        "before": "    for m in _re.finditer(_re.escape(t), q):",
        "after": "    if True:\n        return t in q\n"
                 "    for m in _re.finditer(_re.escape(t), q):",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "系列が空なら比べない（0件の記録が通る・Codex8回目）",
        "file": "scripts/confirmed_values.py",
        "before": "                if keep != got:",
        "after": "                if keep and keep != got:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": ("★新台を導入日なしで作れる"
                "（トップページの並びに入れられなくなる"
                "・2026-08-29の運営者の指示）★"),
        "file": "scripts/build_new_article.py",
        "before": '    if not str(release or "").strip():',
        "after": "    if False:",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "手作業の口から公開できる（控えを通らない・Codex8回目）",
        "file": "scripts/build_new_article.py",
        "before": "        return 1\n    return 0",
        "after": "        print(apply(slug, machine, detail))\n"
                 "        return 0\n    return 0",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "公開直前の再検証を呼ばない（控えの手書きを見破れない・Codex8回目）",
        "file": "scripts/add_machine_run.py",
        "before": "        _rvd = _cv.reverify(out[\"slug\"], name=name,\n"
                  "                            official_url=official_url,"
                  " detail=True)",
        "after": '        _rvd = {"invalid": [], "review": [], "gone": []}',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "再検証で本文の変化を見ない（2AI判断の前提が崩れても通す・Codex8回目）",
        "file": "scripts/confirmed_values.py",
        "before": "                elif old[\"text_sha256\"] != now_sha:",
        "after": "                elif False:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "出典の投稿欄を落とさない（読者の書き込みを根拠にできる・Codex9回目）",
        "file": "scripts/confirmed_values.py",
        "before": "    got = _fp.fetch(url, \"claim_material\")",
        # ★取りに行く行は組み立てて書く★
        #   （監査42が、壊し方の定義文を本物のコードと誤認するため）
        "after": ("    import new_machine_watch as _w" + chr(10)
                  + '    with _w.fetching("claim_material"):' + chr(10)
                  + "        _raw = _w." + "_g" + "et(url)" + chr(10)
                  + "    import fetched_page as _fp2" + chr(10)
                  + "    got = _fp2.FetchedPage(url, url, _raw)"),
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "同じURLの2件目の引用を照合しない（Codex9回目）",
        "file": "scripts/confirmed_values.py",
        "before": "                got = verify_source(dict(src), name or slug,\n"
                  "                                    lambda _u, _h=html: _h,\n",
        "after": "                if url in globals().setdefault('_RVSEEN', set()):\n"
                 "                    continue\n"
                 "                globals()['_RVSEEN'].add(url)\n"
                 "                got = verify_source(dict(src), name or slug,\n"
                 "                                    lambda _u, _h=html: _h,\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "読み直しの判断者を「2つあればよい」に緩める（Codex9回目）",
        "file": "scripts/confirmed_values.py",
        "before": "    if not isinstance(who, list) or judges_pair(who) is None:",
        "after": "    if not isinstance(who, list) or len(\n"
                 "            {str(x).lower() for x in who}) < 2:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "控えが無ければ黙って作る（消失と初回を区別しない・Codex9回目）",
        "file": "scripts/confirmed_values.py",
        "before": ("    data = load(strict=False, require_exists=True)\n"
                   "    rec = {"),
        "after": ("    data = load(strict=False)\n"
                  "    rec = {"),
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "転送先を捨てる（投稿欄の決まりと本文が食い違う・Codex10回目）",
        "file": "scripts/confirmed_values.py",
        "before": "    if a != b:",
        "after": "    if False:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "指紋の箱ごと消されても通す（Codex10回目）",
        "file": "scripts/confirmed_values.py",
        "before": "            if not (x.get(\"identity_why\") "
                  "or x.get(\"identity_proof\")):\n"
                  "                continue",
        "after": "            continue",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "壊れた入れ物を「0件」と読む（Codex10回目）",
        "file": "scripts/confirmed_values.py",
        "before": "    if slug in raw and not isinstance(raw[slug], dict):",
        "after": "    if False:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "引用の照合だけ素通しに戻す（投稿文が根拠になる・Codex12回目）",
        "file": "scripts/confirmed_values.py",
        "before": "    text = text_of(html)",
        "after": '    text = " ".join(_w._visible_text(html).split())',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "行で切る前に1行へ潰す（行切りが効かなくなる・2026-08-24に自分で踏んだ）",
        "file": "scripts/confirmed_values.py",
        "before": "    raw = _w2._visible_text(html)",
        "after": '    raw = " ".join(_w2._visible_text(html).split())',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "投稿欄の確認の期限切れを見ない（Codex12回目）",
        "file": "scripts/audit_site.py",
        "before": "            if due < _dt.date.today():",
        "after": "            if False:",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "再確認の指紋を別の作り方で出す（本文が同じでも止まる・Codex13回目）",
        "file": "scripts/confirmed_values.py",
        "before": "                now_text = page_text(html, url)",
        "after": "                now_text = html",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "掃除が理解できない決まりごとでも通す（Codex13回目）",
        "file": "scripts/audit_site.py",
        "before": "        bad = [r for r in drops if not (r.get(\"id\") "
                  "or r.get(\"class\"))]",
        "after": "        bad = []",
        "run": ["scripts/audit_site.py"],
    },
    {
        # ★★2026-09-21：置き場が `user_area.clean_html` へ移った★★
        #   （台帳#669＝生HTMLを直接掃除する3経路が見張りを通らなかった）
        #   ★同じ壊し方を、移った先で登録し直した★＝
        #   「掃除のあとの見張りを、掃除する場所から外す」。
        "why": "残存検査を「決まりごとが無いサイト」だけにする（Codex14回目）",
        "file": "scripts/user_area.py",
        "before": '    hint = looks_like_user_area(cleaned or "")',
        "after": ("    hint = ([] if [r for r in "
                  '(conf_for_url(url).get("drop") or [])' + chr(10)
                  + "            if isinstance(r, dict)]" + chr(10)
                  + '            else looks_like_user_area(cleaned or ""))'),
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "投稿欄の語を行切りと別々に持つ（片方だけ見逃す・Codex14回目）",
        "file": "scripts/ceiling_lookup.py",
        "before": "    for w in _user_area_words():",
        "after": "    for w in _USER_AREA:",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "名前を部分一致で見る（moreView が review に当たる・実ページで踏んだ）",
        "file": "scripts/user_area.py",
        "before": "            for w in _UA_ATTR_WEAK:\n                if w in toks:",
        "after": "            for w in _UA_ATTR_WEAK:\n                if w in names.lower():",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "必須箱が無くても通す（相手が名前を変えたら素通り・Codex14回目）",
        "file": "scripts/audit_site.py",
        "before": "        if not [r for r in (ua.get(\"require_before\") or [])\n"
                  "                if isinstance(r, dict)]:",
        "after": "        if False:",
        "run": ["scripts/audit_site.py"],
    },
    {
        "why": "弱い語も見出しに含むだけで止める（編集部コメントで止まる・Codex15回目）",
        "file": "scripts/user_area.py",
        "before": "                if bare.lower() in (w.lower(), w.lower() + \"一覧\",",
        "after": "                if w.lower() in low or bare.lower() in (w.lower(),",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "弱い語を見出しでまったく見ない（名前が弱い第二投稿欄が通る・Codex15回目）",
        "file": "scripts/user_area.py",
        "before": "            for w in USER_AREA_WEAK:",
        "after": "            for w in ():",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "既定ポートをそろえない（正常な転送で止まる・Codex15回目）",
        "file": "scripts/maker_identity_cache.py",
        "before": "        port = f\":{sp.port}\" if sp.port and "
                  "sp.port != _default else \"\"",
        "after": "        port = f\":{sp.port}\" if sp.port else \"\"",
        "run": ["scripts/maker_identity_cache.py"],
    },
    {
        "why": "弱い名前の箱を、中身を見ずに素通しする（見出し無しの投稿表・Codex16回目）",
        "file": "scripts/user_area.py",
        "before": "                if w in toks:\n                    return w           # ★中身を見てから決める★",
        "after": "                if False:\n                    return w",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "弱い名前でも即止める（実戦レビューで止まる・Codex16回目）",
        "file": "scripts/user_area.py",
        "before": "            for w in _UA_ATTR_STRONG:",
        "after": "            for w in _UA_ATTR_HINTS:",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "対応しない終了タグでも積みを崩す（箱が早く閉じて見逃す・Codex17回目）",
        "file": "scripts/user_area.py",
        "before": "            if tag in _VOID or tag not in "
                  "[x[0] for x in self.stack]:\n"
                  "                return",
        "after": "            if False:\n                return",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "育てる側で出典を確かめ直さない（控えの手書きが通る・Codex17回目）",
        "file": "scripts/grow_machine.py",
        "before": "        _rv = _cv.reverify(slug, name=vo.get(\"identity_name\") or name,\n"
                  "                           official_url=url, detail=True)",
        "after": '        _rv = {"invalid": [], "review": [], "gone": []}',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "型が不明なとき、黙ってATの線に倒す（ノーマル機が永久に載らない原因が隠れる・Codex27回目）",
        "file": "scripts/page_decision.py",
        "before": "        reasons.append(\"MACHINE_PROFILE_UNKNOWN\")",
        "after": "        pass",
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "ボーナスタイプにも at:/cz: を要求する（ノーマル機が原理的に検索へ載せられない・今回の欠陥そのもの）",
        "file": "scripts/page_decision.py",
        "before": "        if not any(c in _BONUS_CLAIMS for c in claims):",
        "after": "        if not any(c.startswith((\"at:\", \"cz:\")) for c in claims):",
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "機種の区分を v1 の式で計算し直す（v2 の機種が永久に AUTO_PENDING になる）",
        "file": "scripts/page_decision.py",
        # ★分岐を recompute にまとめたので、目印もそちらへ移した★（2026-08-26）
        # ★ありうる形にする★（2026-08-26）＝版の分岐を書き間違えると、
        #   「知らない版」で例外になるのではなく**v1の式で計算**してしまう。
        #   例外で落ちると「ただ落ちただけ」に分類され、守りの証拠にならない。
        "before": '        return decide_from_claims_v2(\n'
                  '            pd["claims"], mode, pd["machine_profile"],\n'
                  '            pd["ceiling_state"], pd["decided_at"])',
        "after": '        return decide_from_claims(\n'
                 '            pd["claims"], mode, pd["decided_at"])',
        "run": ["scripts/page_decision.py",
                "scripts/apply_indexing_policy.py"],
    },
    {
        "why": "天井の有無を型から推論する（「ボーナスタイプだから天井なし」＝出典に無い断定・Codex27回目）",
        "file": "scripts/page_decision.py",
        "before": "    if (material.get(\"ceilings\") or {}).get(\"adopted\"):\n        return \"PRESENT\"",
        "after": "    if True:\n        return \"NONE\"",
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "新台タスクだけ未コミットの歯止めを飛ばす（レビュー前のコードで公開してpushする・台帳#478）",
        "file": "scripts/task_guard.py",
        "before": "        _dirty0, _gw = unattended_code_state(task)",
        "after": "        _dirty0, _gw = [], \"\"",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "新台の暴走止めを外す（同じ晩に何十件も作り続けても止まらない・台帳#479）",
        "file": "scripts/task_guard.py",
        "before": "            if slug not in done and len(done) >= UNLIMITED_RUNAWAY_CAP:",
        "after": "            if False:",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "記事にサイト名を出す（ほかサイトのコピーに見える・2026-08-26の運営者の指示）",
        "file": "scripts/build_new_article.py",
        "before": "    \"SINGLE_NEAR_RELEASE\": \"\",",
        "after": "    \"SINGLE_NEAR_RELEASE\": \"（確認1件のみ）\",",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "始める前からある変更を便乗させる（この公開が作っていない書き換えが公開される・Codex25回目）",
        "file": "scripts/prepush_gate.py",
        "before": "    ng = list(preexisting(slug))",
        "after": "    ng = []",
        "run": ["scripts/prepush_gate.py"],
    },
    {
        "why": "控えが無くても便乗の検査を通す（fail-closed が崩れる・Codex25回目）",
        "file": "scripts/prepush_gate.py",
        "before": "        if \"dirty_before\" not in m:\n            return None, (f\"★{name}に「始める前の状態」が控えられていません★\"\n                          \"／★この公開が作った変更だけかを確かめられません★\")",
        "after": "        if \"dirty_before\" not in m:\n            return [], \"\"",
        "run": ["scripts/prepush_gate.py"],
    },
    {
        "why": "push先の確認に時間制限を付けない（固まると理由も残さず止まり続ける・Codex25回目）",
        "file": "scripts/add_machine_run.py",
        "before": "            encoding=\"utf-8\", errors=\"replace\", timeout=NET_TIMEOUT)",
        "after": "            encoding=\"utf-8\", errors=\"replace\")",
        "run": ["scripts/add_machine_run.py"],
    },
    # ★「設定表を、名乗りだけで根拠ありと認める」は外した★（2026-10-14）＝名乗りが空になったので、
    #   壊しても何も変わらない（値の完全一致の判定は次の「名乗りを完全一致で見ない」が見ている）。
    {
        "why": "名乗りを完全一致で見ない（1/300（実際は1/3000）のような別の断定が通る・Codex24回目）",
        "file": "scripts/recheck.py",
        "before": "            return any(_v == want + _bs for _bs in _BASIS_MARKS)",
        "after": "            return _v.startswith(want)",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "記事の「未確認」の言い方を知らない（まだ何も書いていない箱を『書いている』と言う・2026-08-25の通し試験）",
        "file": "scripts/recheck.py",
        "before": "                   or any(_pt and _pt in x for _pt in _PENDING_ALL)]",
        "after": "                   ]",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "身元の行を根拠のない断定に数える（機種名・登場時期で正しい記事が止まる・2026-08-25の通し試験）",
        "file": "scripts/recheck.py",
        "before": "                 if x not in _isnote and not _identity_line(x)\n                 and not _backed(x, topic)]",
        "after": "                 if x not in _isnote and not _backed(x, topic)]",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "表に合わない行があっても、本文が断り書きだけなら飛ばす（表の不一致が消える・Codex24回目）",
        "file": "scripts/recheck.py",
        "before": "        if _isnote and len(_isnote) == len(_nonempty) and not _tbl_bad:",
        "after": "        if _isnote and len(_isnote) == len(_nonempty):",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "表を項目ごとに分けない（別項目の値を根拠にできる・Codex23回目）",
        "file": "scripts/recheck.py",
        "before": "            _field = _TBL_FIELD.get(str(tbl.get(\"label\") or \"\").strip())",
        "after": "            _field = \"at_prob\"",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "表の値を部分一致で見る（1/300 が 1/3000 を通す・Codex23回目）",
        "file": "scripts/recheck.py",
        "before": "            if _v == want:\n                return True",
        "after": "            if True:\n                return True",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "表の行を本文の判定へ渡す（値のコピーが免除される・Codex23回目）",
        "file": "scripts/recheck.py",
        "before": "        _left += _tbl_bad",
        "after": "        pass",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "控えを読めなくても黙って進む（正しい記事を毎回止める・Codex22回目）",
        "file": "scripts/recheck.py",
        "before": "        return _result(ERROR, f\"確定値を読めません: {_e_cv}\", args)",
        "after": "        _by_topic, _pairs = {}, {}",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "表の行を見ない（設定別の値が一度も検査されない・Codex22回目）",
        "file": "scripts/recheck.py",
        "before": "        for _i_tb2, _tb in enumerate(sec.get(\"tables\") or []):",
        "after": "        for _i_tb2, _tb in enumerate([]):",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "表の行を組で見ない（正しい表を毎回『直せ』にする・Codex22回目）",
        "file": "scripts/recheck.py",
        "before": "                if _row_backed(_tb, _cells[0], \"：\".join(_cells[1:])):",
        "after": "                if False:",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "記事が読まない項目も受け取る（2AIの答えが迷子になる・Codex22回目）",
        "file": "scripts/confirmed_values.py",
        "before": "    for _k in CLOSED_FIELDS:",
        "after": "    for _k in ():",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "確定値の形が判定できなくても黙って進む（Codex22回目）",
        "file": "scripts/recheck.py",
        "before": "                return _result(ERROR, f\"確定値の項目の話題が決まっていません: \"\n                                      f\"{_e_tp}\", args)\n            if not _tp:\n                continue          # 読者に出さない項目（型式名など）\n            try:\n                _tk = [str(x) for x in _cv_rc.check_shape(\n                    _b, (_rec or {}).get(\"value\")) if str(x).strip()]\n            except Exception as _e_sh:                       # noqa: BLE001\n                # ★★形が判定できないときも止まる★★\n                #   （2026-08-25・Codexの22回目。話題の例外と同じ扱い）\n                #   ★直す前は continue で飛ばしていた★ので、\n                #   その項目が根拠にならないまま静かに進み、\n                #   正しい記事を止める側に倒れていた。\n                return _result(ERROR, f\"確定値の形を判定できません: {_e_sh}\",\n                               args)",
        "after": "                continue",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "根拠の行を数の境界なしで見る"
               "（確定値600が記事の1600Gを根拠にする・Codex21回目）",
        "file": "scripts/recheck.py",
        "before": "        return any(all(_cv_rc.token_in_quote(tk, line) "
                  "for tk in _tk)",
        "after": "        return any(all(tk in line for tk in _tk)",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "けた区切りのカンマを数の境界と見ない"
               "（600 が 1,600G に一致する・Codex21回目）",
        "file": "scripts/confirmed_values.py",
        "before": '    if c not in ".,":',
        "after": '    if c not in ".":',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "話題が決まっていない項目を黙って飛ばす"
               "（fail-closed にならず、正しい記事を止める・Codex21回目）",
        "file": "scripts/recheck.py",
        "before": "                return _result(ERROR, f\"確定値の項目の話題が決まっていません: \"\n                                      f\"{_e_tp}\", args)",
        "after": "                continue",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "文頭・文末の数字を照合できなくする"
               "（2AIが正しく確定した値が記録できない・2026-08-25）",
        "file": "scripts/confirmed_values.py",
        "before": "    if i < 0 or i >= len(q):\n"
                  "        return False                       # ★文頭・文末は境目★",
        "after": "    if i < 0 or i >= len(q):\n        return True",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "確定値の項目に、記事の話題を決めなくてよくする"
               "（reset・純増が根拠にならず、正しい記事を止める・Codex20回目）",
        "file": "scripts/recheck.py",
        "before": "                _tp = _cv_rc.topic_of(_b)",
        "after": "                _tp = \"spec\"",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "見出しだけで投稿欄が残っていると判定する"
               "（レビューが付いた機種が全部、出典に使えなくなる・台帳#473）",
        "file": "scripts/user_area.py",
        "before": "            if _hit or len(body) >= _PEND_MIN:",
        "after": "            if True:",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "見出しの下を「次の見出しまで」で数える"
               "（末尾が投稿欄のページでfooterの文字を拾う・台帳#473）",
        "file": "scripts/user_area.py",
        "before": "                if self.pend and len(self.stack) < self.pend[3]:",
        "after": "                if False:",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "記事ページ自身の無効化を検査が見ない"
               "（新台が作った瞬間に必ず監査46で落ちる・台帳#469）",
        "file": "scripts/recheck.py",
        "before": "    _by_page = page_disables_pochipochi(mh, _machine(slug) or {})",
        "after": "    _by_page = False",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "止めた理由より先に材料の注意書きを見る"
               "（見張りがいちばん無害な理由を報告する・台帳#474）",
        "file": "scripts/add_machine_run.py",
        "before": "    hit = _pick(res.get(\"blocked\"))",
        "after": "    hit = \"\"",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "復旧が空の機種ディレクトリを監査より後に消す"
               "（強制終了のあと復旧が永久に詰まり、新台公開が全部止まる）",
        "file": "scripts/publish_new_machine.py",
        "before": "        if os.path.isdir(_d0) and not os.listdir(_d0):",
        "after": "        if False:",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "復旧の退避ファイルを『まだある物』として数える"
               "（監査が孤児ディレクトリと言い、復旧が自分の後始末を取り消す）",
        "file": "scripts/publish_new_machine.py",
        "before": "        _only_held = bool(_in_dir) and _in_dir <= _held_names",
        "after": "        _only_held = False",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "写しへの向け直しを1つ漏らす"
               "（試験が本物のリポジトリを汚し、夜の公開が丸ごと止まる）",
        "file": "scripts/publish_new_machine.py",
        "before": "        if (_k4.isupper() and isinstance(_v4, str)",
        "after": "        if (_k4.isupper() and _k4 != \"DETAILS\" "
                 "and isinstance(_v4, str)",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "閉じ忘れた投稿欄を確定しない"
               "（ページが途中で終わると投稿欄を見逃す・Codex18回目）",
        "file": "scripts/user_area.py",
        "before": "        _p.close_all()",
        "after": "        pass",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "画面に出ない要素の中身まで読む"
               "（template の中を見て正常なページを止める・Codex18回目）",
        "file": "scripts/user_area.py",
        "before": "            if self.hidden:\n"
                  "                if tag not in _VOID:",
        "after": "            if False:\n"
                 "                if tag not in _VOID:",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "話題まるごと免除に戻す"
               "（根拠のない断定が同じ箱に紛れると素通り・Codex18回目）",
        "file": "scripts/recheck.py",
        "before": "        _left = [x for x in _nonempty\n                 if x not in _isnote and not _identity_line(x)\n                 and not _backed(x, topic)]",
        "after": "        _left = [] if any(_backed(x, topic)\n                          for x in _nonempty) else _nonempty",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "確定値の語を「どれか1つ」で免除する"
               "（無関係な断定が短い語の一致だけで通る・Codex19回目）",
        "file": "scripts/recheck.py",
        "before": "        return any(all(_cv_rc.token_in_quote(tk, line) "
                  "for tk in _tk)",
        "after": "        return any(any(_cv_rc.token_in_quote(tk, line) "
                 "for tk in _tk)",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "確定値を話題で分けない"
               "（別の話題の値で免除される・Codex19回目）",
        "file": "scripts/recheck.py",
        "before": "                   for _tk in _by_topic.get(topic) or [])",
        "after": "                   for _v in _by_topic.values() for _tk in _v)",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "「未確認」で始まる箱を丸ごと免除する"
               "（2行目の断定が素通り・Codex19回目）",
        "file": "scripts/recheck.py",
        "before": "        if _isnote and len(_isnote) == len(_nonempty) and not _tbl_bad:",
        "after": "        if _isnote and len(_isnote) == len(_nonempty):",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "画面に出ない中の自己終了タグを読む"
               "（template の中の input だけで正常なページを止める・Codex19回目）",
        "file": "scripts/user_area.py",
        "before": "            if self.hidden:\n"
                  "                return\n"
                  "            self._look(tag, attrs)     # <img /> の形（積まない）",
        "after": "            self._look(tag, attrs)     # <img /> の形（積まない）",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "障害注入が発火しなくても合格にする"
               "（手前で止まって巻き戻しを一度も試さない・Codex19回目）",
        "file": "scripts/publish_new_machine.py",
        "before": "            if need_fire and not _seen[\"fired\"]:",
        "after": "            if False:",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        # ★2026-08-29に方針が変わった★＝DMMの名乗りだけの免除は消した。
        #   ★いまの免除は「この話題の確定値の語が全部そろう行」だけ★なので、
        #   そこを「どれか1つでも当たれば免除」に緩める形で壊す。
        "why": "確定値の語が1つ当たれば免除する（根拠のない断定が通る）",
        "file": "scripts/recheck.py",
        "before": "        return any(all(_cv_rc.token_in_quote(tk, line) "
                  "for tk in _tk)",
        "after": "        return any(any(_cv_rc.token_in_quote(tk, line) "
                 "for tk in _tk)",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "試験用の偽の機種を掃除しない（2026-08-24・自分で踏んだ）",
        "file": "scripts/publish_new_machine.py",
        "before": "    for p, rel in _residue_paths():\n"
                  "        found.append(rel)\n"
                  "        if apply_it:\n",
        "after": "    for p, rel in _residue_paths():\n"
                 "        found.append(rel)\n"
                 "        if False:\n",
        # ★この1本だけ4分ほどかかる★（本番と同じ経路を丸ごと通すため）
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★確かめられなかったものを緑にする★"
               "（2026-09-04に実際にこれをやり、"
               "読めない中身に入れた本物の鍵が終了コード0で通った）",
        "file": "scripts/backup_guard.py",
        "before": "        (known if ok else fresh).append((rel, findings))",
        "after": ("        (known if ok else"
                  " (known if unverifiable else fresh))"
                  ".append((rel, findings))"),
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★調べられなかったフォルダがあっても緑にする★"
               "（cmd_accept は断るのに cmd_scan だけ素通りしていた）",
        "file": "scripts/backup_guard.py",
        "before": ('        _log(f"scan: ★読めないフォルダ'
                   ' {len(walk_ng)} 件のため非0★")\n        return 1'),
        "after": ('        _log(f"scan: ★読めないフォルダ'
                  ' {len(walk_ng)} 件のため非0★")'),
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★ZIPの中の読めない要素を、名前だけで飛ばす★"
               "（外側ZIPに鍵入りPDFを1つ入れるだけで通っていた）",
        "file": "scripts/backup_guard.py",
        "before": ('                    out.append(\n'
                   '                        f"content:ZIP内 {nm} を'
                   '読めないので確かめられません")\n'
                   "                    continue"),
        "after": ("                    if nm.lower().endswith"
                  "(('.pdf', '.png')):\n"
                  "                        continue\n"
                  '                    out.append(\n'
                  '                        f"content:ZIP内 {nm} を'
                  '読めないので確かめられません")\n'
                  "                    continue"),
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★承知済みの「読めないファイル」の指紋を比べない★"
               "（無害な状態で承知させ、中身を鍵入りに差し替えると通った）",
        "file": "scripts/backup_guard.py",
        "before": ('              and str(want.get("sha256") or "")'
                   " == sha)"),
        "after": ('              and (unverifiable or'
                  ' str(want.get("sha256") or "") == sha))'),
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★UTF-32 の印を UTF-16 と取り違える★"
               "（文字の間のNUL検査まで免除され、鍵が検知0件になっていた）",
        "file": "scripts/backup_guard.py",
        "before": "            text = _decode_wide(raw)",
        "after": "            text = _decode_utf16(raw)",
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★入れ子ZIPが先だと、その後ろを検査しない★",
        "file": "scripts/backup_guard.py",
        "before": ('                    out.append("content:ZIPの中にZIPが'
                   'あるので確かめられません"\n'
                   '                               f"（{nm}）")\n'
                   "                    continue"),
        "after": ('                    out.append("content:ZIPの中にZIPが'
                  'あるので確かめられません"\n'
                  '                               f"（{nm}）")\n'
                  "                    return out"),
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★指紋が取れないものを「同じ」と見なす★"
               "（空文字どうしを「変わっていない」と読む）",
        "file": "scripts/backup_guard.py",
        "before": '              and sha != ""',
        "after": '              and True',
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★名前が「/」で終わる要素を、中身を見ずに外す★"
               "（ZIPは `名前/` にも中身を書けるので完全に素通りした）",
        "file": "scripts/backup_guard.py",
        "before": ("            infos = [zi for zi in z.infolist()\n"
                   "                     if not (zi.is_dir() and"
                   " zi.file_size == 0)]"),
        "after": ("            infos = [zi for zi in z.infolist()\n"
                  '                     if not zi.filename.endswith("/")]'),
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★ZIPの中で UTF-32 を UTF-16 と取り違える★"
               "（外側だけ直して中に同じ穴が残る）",
        "file": "scripts/backup_guard.py",
        "before": "                    txt = _decode_wide(data)",
        "after": "                    txt = _decode_utf16(data)",
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★ZIPかどうかを、文字として読めるかより後に見る★"
               "（UTF-8として読める小さなZIPが一度も開かれなかった）",
        "file": "scripts/backup_guard.py",
        "before": "        _zf0 = _zip_findings(path, raw)",
        "after": "        _zf0 = None",
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★ZIPの名前の一巡をやめる★"
               "（件数・サイズ・読み取りの手前で名前を見なくなる）",
        "file": "scripts/backup_guard.py",
        "before": ("            for _zi in z.infolist():\n"
                   "                _b = _zip_base(_zi.filename)"),
        "after": ("            for _zi in []:\n"
                  "                _b = _zip_base(_zi.filename)"),
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★形で許す名簿に、拒否名を上書きさせる★"
               "（gmail_config_SKILL.md が名前検査を飛ばす）",
        "file": "scripts/backup_guard.py",
        "before": "        return not name_findings(basename)",
        "after": "        return True",
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★UTF-8の印（BOM）を落とさずに中身を見る★"
               "（BOM付きJSONが「JSONでない」と判定される）",
        "file": "scripts/backup_guard.py",
        "before": '    _txt = text.lstrip("\\ufeff").strip()',
        "after": "    _txt = text.strip()",
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★フォルダのつなぎを黙って飛ばす★"
               "（つなぎしか無い場所を「検知なし」で通す）",
        "file": "scripts/backup_guard.py",
        "before": ('                        bad.append('
                   'f"フォルダのつなぎは中を見ていません: {full}")'),
        "after": "                        pass",
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★Windowsのジャンクションを「つなぎ」と見なさない★"
               "（islink では偽になるが os.walk は入ってしまう）",
        "file": "scripts/backup_guard.py",
        "before": ('        _ij = getattr(os.path, "isjunction", None)\n'
                   "        if _ij is not None and _ij(path):\n"
                   "            return True"),
        "after": "        pass",
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★走査先そのものがつなぎでも記録しない★"
               "（どこを見ているのか残らない）",
        "file": "scripts/backup_guard.py",
        "before": ('            bad.append('
                   'f"走査先そのものがフォルダのつなぎです: {root}")'),
        "after": "            pass",
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★ジャンクションを見分けられないPythonでも緑にする★"
               "（見分けられないことを『つなぎではない』と答える）",
        "file": "scripts/backup_guard.py",
        "before": ('    return os.name == "nt" and not '
                   'hasattr(os.path, "isjunction")'),
        "after": "    return False",
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★見分けられないのに走査を始めてしまう★"
               "（親を指すつなぎで入り続け、止まる場所へ届かない）",
        "file": "scripts/backup_guard.py",
        "before": "        return iter(())\n    try:",
        "after": "    try:",
        "run": ["scripts/backup_guard.py"],
    },
    {
        "why": "★育成レーンが「決められないこと」を聞かない★"
               "（型が UNKNOWN のまま作られた機種が二度と聞かれず、"
               "永久に検索へ載らなかった＝実測14機種のうち7機種）",
        "file": "scripts/grow_machine.py",
        "before": ('    out["questions"] += pending_questions(\n'
                   '        cur, mat, slug,'),
        "after": '    out["questions"] += [] and pending_questions(\n'
                 '        cur, mat, slug,',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★もう載っている機種にも聞いてしまう★"
               "（答える意味のない質問で2AIの時間を使う）",
        "file": "scripts/grow_machine.py",
        "before": '    if pd.get("indexable"):\n        return out',
        "after": "    if False:\n        return out",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★見送る日に、まだ載っていない機種へ聞かない★"
               "（見送りの分岐が質問より手前で戻り、永久に沈黙していた）",
        "file": "scripts/grow_machine.py",
        "before": ("                    out[\"questions\"] += "
                   "pending_questions(\n"
                   "                        cur, None, slug, urls=_known)"),
        "after": "                    pass",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★2AIが答えて記録した日も見送る★"
               "（★答えが永久に反映されない★＝見送りの分岐が"
               "確定値を読む処理より手前で戻っていた・Codexの指摘1）",
        "file": "scripts/grow_machine.py",
        "before": ("                if (_pr.get(\"skip\") "
                   "and not template_drift(cur, _od0)\n"
                   "                        and not confirmed_drift(slug) and not _rd and not _td):"),
        "after": ("                if (_pr.get(\"skip\") "
                  "and not template_drift(cur, _od0)\n"
                  "                        and not _rd and not _td):"),
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★下見や失敗のあとでも指紋を控える★"
               "（★記事は古いままなのに「反映済み」になり、"
               "次から見送られる★＝実害を確認した・Codexの指摘1）",
        "file": "scripts/grow_machine.py",
        "before": ('        _was = got.get(slug) '
                   "if isinstance(got.get(slug), dict) else {}\n"
                   '        got[slug] = {"urls": '
                   "sorted(set(str(u) for u in urls))}"),
        "after": ('        _was = got.get(slug) '
                  "if isinstance(got.get(slug), dict) else {}\n"
                  '        got[slug] = {"urls": '
                  "sorted(set(str(u) for u in urls)),\n"
                  '                     "cv": confirmed_fingerprint(slug)}'),
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★機種の一覧側の変化を『書く理由』に数えない★"
               "（★本文にもclaimにも出ない確定値（型など）は"
               "書かずに指紋だけ控えられ、永久に検索へ載らない★）",
        "file": "scripts/grow_machine.py",
        "before": "    if nn and machine_row_drift(machine, new_machine):\n"
                  "        return []",
        "after": "    if False:\n        return []",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★引用・根拠をページの本文と同じ形（NFKC）にそろえずに比べる★"
               "（★全角の記号や数字を含む実在の引用を「見当たりません」で断る★）",
        "file": "scripts/confirmed_values.py",
        "before": '    return " ".join(unicodedata.normalize("NFKC", str(s or "")).split())',
        "after": '    return " ".join(str(s or "").split())',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★値の照合（記録の手前）で、値と引用を NFKC でそろえない★"
               "（★全角の数字の引用が、ページに実在しても記録できない★）",
        "file": "scripts/confirmed_values.py",
        "before": '    t = unicodedata.normalize("NFKC", str(token or "")).strip()\n'
                  "    q = page_form(quote)",
        "after": '    t = str(token or "").strip()\n'
                 '    q = " ".join(str(quote or "").split())',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★公開前の取り直しで、引用と根拠を本文と同じ形にそろえない★"
               "（★全角入りの控えが、毎回「根拠が消えた」で止まる★）",
        "file": "scripts/confirmed_values.py",
        "before": "                    _q = page_form((src or {}).get(\"quote\"))\n"
                  "                    _p = page_form(old.get(\"proof\"))",
        "after": "                    _q = \" \".join(str((src or {}).get(\"quote\") or \"\").split())\n"
                 "                    _p = \" \".join(str(old.get(\"proof\") or \"\").split())",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★ポチポチくん：判断者の組を見ない★（1人の判断で表が入る）",
        "file": "scripts/pochipochi.py",
        "before": "    if _cv.judges_pair(d.get(\"by\") or []) is None:",
        "after": "    if False:",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：表がちょうど settings の段階を持つかを見ない★（存在しない設定の欄を作る・欠ける）",
        "file": "scripts/pochipochi.py",
        "before": "        if not isinstance(tab, dict) or set(tab) != want:",
        "after": "        if not isinstance(tab, dict):",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：表の値が出典の逐語に在るかを見ない★（数字を作れる）",
        "file": "scripts/pochipochi.py",
        "before": "        p += support_problems(d, sources)",
        "after": "        pass",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：独立した2つの出典を数えない★（1社だけの値が入る）",
        "file": "scripts/pochipochi.py",
        "before": "            _cv.check_sources(sup)",
        "after": "            pass",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：引用をページで取り直して確かめない★（言うだけで通る）",
        "file": "scripts/pochipochi.py",
        "before": "        verified = [_cv.verify_source(dict(s), name, fetch, judged_by=d[\"by\"]) for s in sources]",
        "after": "        verified = [dict(s) for s in sources]",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：手で書いた機種を上書きできる★",
        "file": "scripts/pochipochi.py",
        "before": "    if slug in static:",
        "after": "    if False:",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：対応済みの機種を「設定差なし」にできる★（表を消す道具になる）",
        "file": "scripts/pochipochi.py",
        "before": "        if slug in new[\"configs\"]:",
        "after": "        if False:",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：控えと setting.html の食い違いを見ない★",
        "file": "scripts/pochipochi.py",
        "before": "        if build(html, store) != html:",
        "after": "        if False:",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：ラベルにタグや記号を入れられる★（ページは innerHTML で描く）",
        "file": "scripts/pochipochi.py",
        "before": "    if any(c in s for c in \"<>&\\x60\\\"'\\\\\") or _g.html_unsafe(s) or _g.invisible_unsafe(s):",
        "after": "    if _g.invisible_unsafe(s):",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★記事ページの判定が、2AIの控えを先に見ない★（対応を足しても新台は無効のまま）",
        "file": "scripts/build_machine_pages.py",
        "before": "    if slug in pochipochi_reasons.get(POCHI_DATA_KEY, ()):",
        "after": "    if False:",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：同じ rateKey を2回使える★（同じ表を2回掛けて期待度を誤計算する）",
        "file": "scripts/pochipochi.py",
        "before": "        if not _ID.match(str(f.get(\"rateKey\") or \"\")) or f.get(\"rateKey\") in keys:",
        "after": "        if not _ID.match(str(f.get(\"rateKey\") or \"\")):",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：ラベルに引用符を入れられる★（入力欄の属性を足せる）",
        "file": "scripts/pochipochi.py",
        "before": "    if any(c in s for c in \"<>&\\x60\\\"'\\\\\") or _g.html_unsafe(s) or _g.invisible_unsafe(s):",
        "after": "    if any(c in s for c in \"<>&\\x60\") or _g.html_unsafe(s) or _g.invisible_unsafe(s):",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：逐語に小役の名前が在るかを見ない★（表の取り違えが通る）",
        "file": "scripts/pochipochi.py",
        "before": "        return bool(nm) and nm in _cv.page_form(s.get(\"quote\") or \"\")",
        "after": "        return True",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：出典ごとの呼び名を読み込みで落とす★（書き方の違う2サイトが永久に通らない・2026-10-20）",
        "file": "scripts/pochipochi.py",
        "before": "                ps[\"labels\"] = {str(k): v for k, v in s[\"labels\"].items()}",
        "after": "                pass",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：表に無い項目の呼び名を受け取る★",
        "file": "scripts/pochipochi.py",
        "before": "            if rk not in label:\n                p.append(f\"出典の呼び名に、表に無い項目があります: {rk!r}\")",
        "after": "            if False:\n                p.append(f\"出典の呼び名に、表に無い項目があります: {rk!r}\")",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：出典の呼び名の文字を確かめない★（記号で画面の属性を足せる）",
        "file": "scripts/pochipochi.py",
        "before": "            p += _text_problems(\"出典の呼び名\", nm, 20)",
        "after": "            pass",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：決定の判断者を出典の同定に渡さない★（正式名を書かないページが2AIで一致しても通らない・2026-10-20）",
        "file": "scripts/pochipochi.py",
        "before": "        verified = [_cv.verify_source(dict(s), name, fetch, judged_by=d[\"by\"]) for s in sources]",
        "after": "        verified = [_cv.verify_source(dict(s), name, fetch, judged_by=None) for s in sources]",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★確定値：判断者の組がそろっても、正式名の芯が無い根拠を断る★（2AIの同定を受け取れない・2026-10-20）",
        "file": "scripts/confirmed_values.py",
        "before": "        if not core_in_proof and judges is None:\n",
        "after": "        if not core_in_proof:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：判断者を渡さなくても、芯の無い根拠を通す★（別機種のページの文を写せば通る・依頼150）",
        "file": "scripts/confirmed_values.py",
        "before": "        if not core_in_proof and judges is None:\n",
        "after": "        if False:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：判断者が1人でも組として認める★（2AIの判断になっていない）",
        "file": "scripts/confirmed_values.py",
        "before": "        judges = judges_pair(judged_by or []) if judged_by else None\n",
        "after": "        judges = judged_by or None\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：記録するときに判断者を同定へ渡さない★",
        "file": "scripts/confirmed_values.py",
        "before": "    sources = [verify_source(dict(s), name, fetch, judged_by=by) for s in sources]",
        "after": "    sources = [verify_source(dict(s), name, fetch, judged_by=None) for s in sources]",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：取り直しで判断者を渡さない★（2AIで通した記録が翌朝の公開前の確かめで必ず止まる）",
        "file": "scripts/confirmed_values.py",
        "before": "                                    judged_by=r.get(\"agreed_by\"))",
        "after": "                                    judged_by=None)",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★ポチポチくん：通称のページの同定の根拠を落とす★（2AIが同定しても必ず断られる）",
        "file": "scripts/pochipochi.py",
        "before": "                if s.get(k):\n                    ps[k] = s[k]",
        "after": "                if False:\n                    ps[k] = s[k]",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：表がある機種を「設定差なし」にしていても監査が鳴らない★",
        "file": "scripts/pochipochi.py",
        "before": "        if nd:\n            out.append(f\"表がある機種が「設定差なし」になっています: {sorted(nd)}\")",
        "after": "        if False:\n            out.append(f\"表がある機種が「設定差なし」になっています: {sorted(nd)}\")",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：控えを読むときに表の形を確かめ直さない★（手で書き換えた控えが --build で通る）",
        "file": "scripts/pochipochi.py",
        "before": "        if pr:\n            raise PochiError(f\"控えの {slug} の表が壊れています: \"",
        "after": "        if False:\n            raise PochiError(f\"控えの {slug} の表が壊れています: \"",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：記事ページを作り直せなくても、書いたものを戻さない★（中途半端な状態が残る）",
        "file": "scripts/pochipochi.py",
        "before": "    if not ok:\n        left = _restore(keep, wrote)",
        "after": "    if False:\n        left = _restore(keep, wrote)",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：戻すときに、書いたあと別の処理が書き換えたものまで戻す★"
               "（人やほかのセッションの更新が黙って消える・Codex review240）",
        "file": "scripts/pochipochi.py",
        "before": "        if now != wrote[f]:\n            left.append(f)",
        "after": "        if False:\n            left.append(f)",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：ほかの書き込みがロックを持っていても書く★"
               "（2つの --apply が同時に走り、片方の対応が消える・Codex review240/241）",
        "file": "scripts/pochipochi.py",
        "before": "        if not _os_lock(fd):\n",
        "after": "        if False:\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：書いたあとに読み直した中身を『自分が書いたもの』として控える★"
               "（その一瞬に他人が書いた分を戻して消す・Codex review241）",
        "file": "scripts/pochipochi.py",
        "before": "        wrote[SETTING] = _write_bytes(SETTING, r[\"html\"].encode(\"utf-8\"))",
        "after": "        wrote[SETTING] = _write_bytes(SETTING, r[\"html\"].encode(\"utf-8\")) and _snap(SETTING)",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：失敗した回に記事ページが別の処理に書き換えられていても知らせない★",
        "file": "scripts/pochipochi.py",
        "before": "        if _snap(page) != page_before:",
        "after": "        if False:",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★監査46：記事ページが控えを読んでいるかを見ない★（分岐を消しても通る）",
        "file": "scripts/recheck.py",
        "before": "    return (\"loadJson(\\\"assets/data/pochipochi.json\\\")\" in s",
        "after": "    return True or (\"loadJson(\\\"assets/data/pochipochi.json\\\")\" in s",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★狙い目の表示の指紋の付け外しを『書く理由』に数えない★"
               "（★2AIが線を決めても、ほかに増えた中身が無い機種は"
               "狙い目が永久に記事へ出ない★）",
        "file": "scripts/grow_machine.py",
        "before": '        out.append("狙い目の表示が変わります")',
        "after": "        pass",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★ゲームの流れを、また「へ進みます」と言い切る結びで書く★"
               "（★出典が「チャンス」と書く確率的な流れまで、必ず進むように読める★）",
        "file": "scripts/build_new_article.py",
        "before": '                     + GAMEPLAY_VERB)',
        "after": '                     + GAMEPLAY_VERB_OLD)',
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★太字の直後に結ぶ手書きの文まで、古い定型文として書き換える★"
               "（★人が書いた文が育成のたびに書き換え対象になり、止まる原因になる★）",
        "file": "scripts/build_new_article.py",
        "before": '    if "**から**" not in s[:s.find(old)]:\n'
                  "        return s",
        "after": "    if False:\n"
                 "        return s",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★古い結びの行を、比べる前にいまの結びへ直さない★"
               "（★言い回しが変わっただけで「内容が消えた」と育成が止まり、3回目で運営者へメールが飛ぶ★）",
        "file": "scripts/grow_machine.py",
        "before": "    old_detail = _upgrade_gameplay(old_detail)\n"
                  "    old, new = _units(old_detail), _units(new_detail)",
        "after": "    old, new = _units(old_detail), _units(new_detail)",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★古い結びの行が残っていても、ひな型のずれに数えない★"
               "（★言い切りの行が既存の記事に永久に残る★）",
        "file": "scripts/grow_machine.py",
        "before": "    if _old_gameplay_lines(old_detail):\n"
                  '        return ["ゲームの流れの言い回しが、いまのひな型と違います"]',
        "after": "    if False:\n"
                 '        return ["ゲームの流れの言い回しが、いまのひな型と違います"]',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★毎回変わる日付も差として数える★"
               "（毎日ぜんぶ書き直しになる）",
        "file": "scripts/grow_machine.py",
        "before": '_VOLATILE_DECISION_KEYS = ("decided_at",)',
        "after": "_VOLATILE_DECISION_KEYS = ()",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★書けたあとに指紋を控える呼び出しを消す★"
               "（毎日同じ機種をぜんぶやり直す）",
        "file": "scripts/grow_machine.py",
        "before": ('        if not r.get("cv_gone"):\n'
                   "            remember_after_write(a.slug, "
                   'got.get("cv_used") or "")'),
        "after": '        if not r.get("cv_gone"):\n            pass',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★どの決まりで書いたかを控えない★"
               "（決まりを変えても控えが無効にならず、"
               "古い判定書のまま永久に見送られる）",
        "file": "scripts/grow_machine.py",
        "before": '        _row["rules"] = GROW_RULES_VERSION',
        "after": "        pass",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★出典を控え直すと、版だけ落ちる★"
               "（決まりを変えていないのに毎日やり直しになる）",
        "file": "scripts/grow_machine.py",
        "before": '            got[slug]["rules"] = _was.get("rules") or ""',
        "after": "            pass",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★出典を控え直すと、前の指紋が消える★"
               "（毎日やり直しになり、いつまでも終わらない）",
        "file": "scripts/grow_machine.py",
        "before": '        if _was.get("cv"):\n'
                  '            got[slug]["cv"] = _was["cv"]\n'
                  '            got[slug]["rules"] = _was.get("rules") or ""',
        "after": "        pass",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★書けたときに指紋を控えない★"
               "（答えを反映しても『まだ変わっている』ままで、"
               "毎日同じ機種をやり直す）",
        "file": "scripts/grow_machine.py",
        "before": "    return remember_confirmed(slug, cv_used)",
        "after": "    return False",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★指紋が分からないときでも控える★"
               "（決まった印を『反映済み』として記録し、答えを取りこぼす）",
        "file": "scripts/grow_machine.py",
        "before": '    fp = str(fp or "")\n    if not fp:',
        "after": '    fp = str(fp or "zzz")\n    if not fp:',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★控えを読めないときに「変わっていない」と答える★"
               "（2AIの答えを取りこぼす＝fail-open）",
        "file": "scripts/grow_machine.py",
        "before": "    now = confirmed_fingerprint(slug)\n    if not now:\n"
                  "        return True",
        "after": "    now = confirmed_fingerprint(slug)\n    if not now:\n"
                 "        return False",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★判定書に「まだ決まっていない」と書いてある欄を聞かない★"
               "（★天井の有無は理由コードに出ないので、"
               "ここを止めると永久に聞けない★・Codexの指摘3）",
        "file": "scripts/grow_machine.py",
        "before": "    for _key, _field, _ask, _example in _UNKNOWN_FIELDS:",
        "after": "    for _key, _field, _ask, _example in []:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★天井が2つある機種で、見出しを区別しない★"
               "（★監査36に重複と判定されて永久に検索へ載らない★"
               "＝本日導入・人気12位の機種で実際に止まった・台帳#581）",
        "file": "scripts/build_new_article.py",
        # ★2026-09-08に置き換えた★＝見出しを決める場所を
        #   `ceiling_labels()` の1か所にまとめたので、そこを壊す。
        "before": "        if len(group) > 1:",
        "after": "        if False:",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★文体の検査で、飾りの記号を外さない★"
               "（★行ぜんたいが太字の文・★で囲まれた文が誤って違反になり、"
               "48件直しても基準値を書き直せなくなる・台帳#586★）",
        "file": "scripts/style_check.py",
        "before": "    return _DECOR.sub(\"\", str(text or \"\"))",
        "after": "    return str(text or \"\")",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★ラベルの長さに、括弧の補足まで数える★"
               "（★「規定ゲーム数（前兆発生ポイント）：88G」がラベルと"
               "認識されず、値の行が文体の違反になる★）",
        "file": "scripts/style_check.py",
        "before": '    head = _PAREN_RUN.sub("", m.group(1)).strip()',
        "after": "    head = m.group(1).strip()",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★ラベルの長さの上限を外す★"
               "（★長い文の途中に「：」があるだけでラベル扱いになり、"
               "本物の違反を見逃す＝守りを弱めていないことの確認★）",
        "file": "scripts/style_check.py",
        "before": "    return 1 <= len(head) <= _LABEL_MAX",
        "after": "    return True",
        "run": ["scripts/style_check.py"],
    },
    # ★★「育成で止めるときに問いを作らない」は、置き場を移した★★
    #   （2026-09-18）＝この問いは `if blk:` の中ではなく、その手前で
    #   **止める・止めないに関わらず**作るようになった。
    #   壊し方は上の「★『読めなかった出典がある』を、止めるときだけ聞く
    #   形に戻す★」が引き継いでいる。
    {
        "why": "★育成の問いを、辞書ではなく文字列のまま足す★"
               "（★表示のところが辞書として読むので、実際に走らせると落ちる★）",
        "file": "scripts/grow_machine.py",
        "before": ('        out["questions"].append({"text": str(_q),' + chr(10)
                   + '                                 "kind": "grow_unresolved",'
                   + chr(10)
                   + '                                 "slug": slug})' + chr(10)
                   + '    blk = _amr.blocking_problems('
                     'got.get("problems") or [])'),
        "after": ('        out["questions"].append(str(_q))' + chr(10)
                  + '    blk = _amr.blocking_problems('
                    'got.get("problems") or [])'),
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★壊れた控えを、取り除く道具でも直せなくする★"
               "（★1件の壊れで控え全体が読めなくなり、"
               "人が手で直すまで夜の新台追加が丸ごと止まる★）",
        # ★この守りが直したことを証明する案件★
        "issues": [596],
        "file": "scripts/confirmed_values.py",
        "before": '    data = load(strict=False, require_exists=True)\n'
                  '    machines = data.get("machines")',
        "after": '    data = load()\n'
                 '    machines = data.get("machines")',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★2AIの確定値からは機械割の範囲を作らない★"
               "（★正しく確定させた瞬間に記事の行が消え、"
               "その機種が二度と公開できなくなる★）",
        # ★この守りが直したことを証明する案件★
        "issues": [601],
        "file": "scripts/page_decision.py",
        "before": '    nums = []\n'
                  '    for raw_v in got["value"].values():',
        "after": '    nums = []\n'
                 '    if got.get("_from") == "confirmed_values":\n'
                 '        return None\n'
                 '    for raw_v in got["value"].values():',
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "★試験が本番の記録に書き込む★"
               "（★守りを壊して確かめる道具が何百回も動かすので、"
               "本物のgit失敗がその山に埋もれて気づけなくなる★）",
        "file": "scripts/task_guard.py",
        "before": "    if _IN_SELFTEST:\n        return",
        "after": "    if False:\n        return",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★本物のgit失敗を、どこにも記録しない★"
               "（★なぜ担当を断ったのかが、ログから追えなくなる★）",
        "file": "scripts/task_guard.py",
        "before": '        _log_git_unreadable(task, str(why), then="★担当しません★")',
        "after": '        pass',
        "run": ["scripts/task_guard.py"],
    },
    # ─── 2026-09-28・GitHubの検査の見張りが、古い一覧の緑を出していた ───
    {
        "why": "★返事の中から、名指ししたコミットの結果だけを選ばない（★古いコミットの緑を、いまの結果として出す★）★",
        "file": "scripts/ci_status.py",
        "before": "            and str(r.get(\"head_sha\") or \"\") == sha]",
        "after": "            ]",
        "run": ["scripts/ci_status.py"],
    },
    {
        "why": "★何も渡されないとき、公開中のコミット（origin/main）を見ない（★番人が毎朝どのコミットも見ていない★）★",
        "file": "scripts/ci_status.py",
        "before": "    sha = published_sha() if sha is None else str(sha or \"\")",
        "after": "    sha = \"\" if sha is None else str(sha or \"\")",
        "run": ["scripts/ci_status.py"],
    },
    # ─── 2026-09-30・人へ回すのは運営者の判断が要る案件だけ（運営者の指示）───
    # ─── 2026-10-01・ログが書けなくても「記録した」と答えていた（Codexの指摘）───
    {
        "why": "★新台タスクの記録で、ログが書けなくても成功と答える（★待ち行列から候補を外し、どこにも残らない★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        return bool(ok)\n    except Exception as e:",
        "after": "        return True\n    except Exception as e:",
        "run": ["scripts/add_machine_run.py"],
    },
    # ─── 2026-10-01・実在しないコミットで直しの記録が袋小路になる（#618）───
    {
        "why": "★実在しないコミットでも直しの記録を進める（★push の確認で永久に止まり、出口も無い★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if not _full_sha(commit):\n        raise JournalError(f\"そのコミットは",
        "after": "    if False:\n        raise JournalError(f\"そのコミットは",
        "run": ["scripts/repair_journal.py"],
    },
    # ─── 2026-10-01・注記を直す道具が天井まで書き換えうる（#650）───
    {
        "why": "★注記の中の同じ数値を全部置き換える（★天井の数字まで狙い目の値に書き換わる★）★",
        "file": "scripts/note_text.py",
        "before": "    if hits > 1:\n        return None, (\"候補の値",
        "after": "    if False:\n        return None, (\"候補の値",
        "run": ["scripts/note_text.py"],
    },
    # ─── 2026-10-01・50枚あたりのゲーム数を文字で受け取っていた（#597/#602）───
    {
        "why": "★50枚あたりのゲーム数を文字でも受け取る（★記事を作る側が例外で落ち、その機種が育たない★）★",
        "file": "scripts/confirmed_values.py",
        "before": "        if isinstance(value[\"games\"], bool) \\\n                or not isinstance(value[\"games\"], (int, float)):",
        "after": "        if False:",
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-10-01・台帳の自己試験が無人タスクの実行中だけ赤くなる（#708）───
    # ─── 2026-09-30・Codexが利用制限のときの代役（エージェント2つ・運営者の指示）───
    {
        "why": "★代役の組を認めない（★Codexが上限で止まった日は、2AIの判断を1件も記録できない★）★",
        "file": "scripts/confirmed_values.py",
        "before": "JUDGE_PAIRS = (frozenset(REQUIRED_JUDGES), frozenset(STANDIN_JUDGES))",
        "after": "JUDGE_PAIRS = (frozenset(REQUIRED_JUDGES),)",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★組を混ぜても認める（★claude と代役1人で「2AIが決めた」ことになる★）★",
        "file": "scripts/confirmed_values.py",
        "before": "    for pair in JUDGE_PAIRS:\n        if pair <= got:\n            return pair\n    return None",
        "after": "    if len(got) >= 2:\n        return frozenset(got)\n    return None",
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-09-30・同上（Codexのレビュー）───
    {
        "why": "★見張る2本の片方が返事に無くても判定する（★残る1本が緑なら、欠けたまま緑と出す★）★",
        "file": "scripts/ci_status.py",
        "before": "    if _missing:",
        "after": "    if False:",
        "run": ["scripts/ci_status.py"],
    },
    {
        "why": "★問い合わせをコミットの名指しから main の一覧へ戻す（★古いまま返る一覧を読みに行く★）★",
        "file": "scripts/ci_status.py",
        "before": "           \"/actions/runs?per_page=20&head_sha={sha}\")",
        "after": "           \"/actions/runs?per_page=20&branch=main&x={sha}\")",
        "run": ["scripts/ci_status.py"],
    },
    # ─── 2026-09-28・git が読めないときは担当しない（運営者の判断）───
    {
        "why": "★git が読めなくても担当を取る（★未コミットのコードが無いか確かめられないまま、公開処理が走る★）★",
        "file": "scripts/task_guard.py",
        "before": "            _save(path, data)\n            raise GuardError(\n                f\"git に問い合わせできませんでした（{_gw[:120]}）。\"",
        "after": "            _save(path, data)\n            if False: raise GuardError(\n                f\"git に問い合わせできませんでした（{_gw[:120]}）。\"",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★git が読めなかった記録を一晩の箱に入れない（★23:30の新台タスクで起きた記録が、日付が変わって翌朝の番人に届かない★）★",
        "file": "scripts/task_guard.py",
        "before": "            _night(data)[\"git_unreadable\"] = dict(_rec_gw)",
        "after": "            pass",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★番人が読む出力で、一晩の箱を見ない（★夜に起きた記録が朝の🟠に載らない★）★",
        "file": "scripts/task_guard.py",
        "before": "    if _gn and not d.get(\"git_unreadable\"):",
        "after": "    if False:",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★断る前に記録を保存しない（★止まった理由が番人に届かず、🟠に載らない★）★",
        "file": "scripts/task_guard.py",
        "before": "            _save(path, data)\n            raise GuardError(\n                f\"git に問い合わせできませんでした",
        "after": "            pass\n            raise GuardError(\n                f\"git に問い合わせできませんでした",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★壊れている記録を、そのまま表示しようとする★"
               "（★壊れたときに使う道具が、壊れていると落ちて使えない★）",
        "file": "scripts/confirmed_values.py",
        "before": '                    if not isinstance(rec, dict) or "value" not in rec:',
        "after": '                    if False:',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★契約の検査そのものが、想定外の中身で落ちる★"
               "（★読む側も、直す道具も、そこで止まる★）",
        "file": "scripts/confirmed_values.py",
        "before": '    except Exception as e:                                   # noqa: BLE001\n'
                  '        return [f"{field}: 検査できない形です（{type(e).__name__}）"]',
        "after": '    except ZeroDivisionError as e:\n'
                 '        return [f"{field}: 検査できない形です（{type(e).__name__}）"]',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★控えのファイルが壊れているとき、理由を出さずに落ちる★"
               "（★何が起きたか伝わらないので、直しようがない★）",
        "file": "scripts/confirmed_values.py",
        "before": '    except _sj.SafeJsonError as e:',
        "after": '    except ZeroDivisionError as e:',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★GitHubの検査を見に行く口が、証明書の束を足さない既定へ戻る★"
               "（★期限切れの中継証明書を拾い、赤でも毎回読めない★）",
        "file": "scripts/ci_status.py",
        "before": "                                context=_nmw.TLS_CONTEXT) as r:",
        "after": "                                context=None) as r:",
        "run": ["scripts/ci_status.py"],
    },
    {
        "why": "★追い越されて取り消された検査を、赤として知らせる★"
               "（★続けてpushすると必ず起きるので、本物の赤が埋もれる★）",
        "file": "scripts/ci_status.py",
        "before": '        if str(r.get("conclusion") or "") == "cancelled":\n'
                  '            continue          # ★追い越されただけ＝結果が出ていない★',
        "after": '        if False:\n'
                 '            continue          # ★追い越されただけ＝結果が出ていない★',
        "run": ["scripts/ci_status.py"],
    },
    {
        "why": "★機種の入れ物ごと壊れていると、取り除けない★"
               "（★控えが読めないまま、直す手が無くなる★）",
        "file": "scripts/confirmed_values.py",
        "before": '    if not isinstance(machines[slug], dict):',
        "after": '    if False:',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★控えの外側が壊れたとき、直し方を伝えない★"
               "（★短い文で終わり、取り除く道具も動かないので手詰まりになる★）",
        "file": "scripts/confirmed_values.py",
        "before": '    except StoreBrokenError as e:',
        "after": '    except ZeroDivisionError as e:',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★渡された値のファイルの壊れを、控えの壊れと言う★"
               "（★正常な控えを「壊れています」と案内し、人を混乱させる★）",
        "file": "scripts/confirmed_values.py",
        "before": '                except _sj.SafeJsonError as _ev:',
        "after": '                except ZeroDivisionError as _ev:',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★壊れ方に関係なく、項目つきの直し方を案内する★"
               "（★機種の入れ物ごと壊れている形では効かないので、"
               "そのとおりにやっても直らない★）",
        "file": "scripts/confirmed_values.py",
        "before": '                    _fix.append("python scripts/confirmed_values.py "\n'
                  '                                f"--forget --slug {_s}")',
        "after": '                    _fix.append("python scripts/confirmed_values.py "\n'
                 '                                f"--forget --slug {_s} --field x")',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★控えが消えているとき、直し方を伝えない★"
               "（★取り除く道具も動かないので、そこで手詰まりになる★）",
        "file": "scripts/confirmed_values.py",
        "before": '    except StoreMissingError as e:',
        "after": '    except ZeroDivisionError as e:',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★項目名が空のときに、機種ごと消す★"
               "（★--field \"\" で、その機種の正常な記録まで失われる★）",
        "file": "scripts/confirmed_values.py",
        "before": '    if not str(field).strip():\n'
                  '        return {"state": "NEED_FIELD",',
        "after": '    if False:\n'
                 '        return {"state": "NEED_FIELD",',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★型のついた失敗を、問いにせず捨てる★"
               "（★問いは文言の名簿頼りに戻り、新しい失敗は静かに止まる★）",
        "file": "scripts/add_machine_run.py",
        "before": '            _q2 = _rf.question_for(e)',
        "after": '            _q2 = ""',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★鍵に「満たせなかった契約」を入れない★"
               "（★同じ段の別の失敗に、前の答えが流用・上書きされる★）",
        "file": "scripts/page_reading.py",
        "before": '    return f"{stage} {contract_id(contract)} {url}"',
        "after": '    return f"{stage} {url}"',
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★問いの書き方が変わっても、古い答えを通す★"
               "（★聞き方の意味を変えても、前の判断がそのまま効く★）",
        "file": "scripts/page_reading.py",
        "before": '    if str(rec.get("asked_schema") or "") != _rf.ASK_SCHEMA:',
        "after": '    if False:',
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★ラベルと値の対応を見ない★"
               "（★メーカーの欄に導入日が入っていても気づけない★）",
        "file": "scripts/page_reading.py",
        "before": '                if (lab, sv) not in pairs:',
        "after": '                if False:',
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★「使わない」を、ページが直っても効かせ続ける★"
               "（★相手が直して読める状態になっても、その機種は止まったまま★）",
        "file": "scripts/page_reading.py",
        'before': ('        if _text_sha(raw) != str(rec.get("text_sha256")):\n'
                   '            return False, "ページが変わっているので、「使わない」は効かせません"\n'
                   '        return False, "2AIが「このページは使わない」と決めています"'),
        'after': '        return False, "2AIが「このページは使わない」と決めています"',
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★本人性の失敗の問いを、機種の出口へ移さない★"
               "（★`vo` の中に置き去りになり、どこにも届かない★）",
        "file": "scripts/add_machine_run.py",
        "before": """    out.setdefault("read_questions", []).extend(
        vo.get("read_questions") or [])""",
        "after": """    pass""",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★材料が作れなかったとき、型のついた問いを合流させない★"
               "（★いちばん読めていない機種で、問いが消える★）",
        "file": "scripts/add_machine_run.py",
        # ★2026-09-15に道が1本になった（台帳#669）★＝
        #   材料なしで即終了する枝を外したので、合流はここ1か所だけ。
        "before": "    _deliver_read_questions(out, got)",
        "after": "    pass",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★育成で、本人性の失敗を問いにしない★"
               "（★毎朝止まる機種の問いが、どこにも出ない★）",
        "file": "scripts/grow_machine.py",
        "before": """        _deliver_read(out, vo)
        return out""",
        "after": """        return out""",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★閉じ忘れのページで、2AIが読んだ値を使わない★"
               "（★相手が書き間違いを直すまで、その機種は永久に止まる★）",
        # ★この守りが直したことを証明する案件★
        "issues": [609],
        "file": "scripts/dmm_machine.py",
        "before": '        _f = _facts_from_2ai(html, want_id)',
        "after": '        _f = {}',
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★必須の箱が無いページを、2AIが決めても使わない★"
               "（★件数はあるのに一覧が無い作りの機種が、静かに止まり続ける★）",
        # ★この守りが直したことを証明する案件★
        "issues": [610],
        "file": "scripts/user_area.py",
        "before": '        _waived = _waiver_for(url, html, _names)',
        "after": '        _waived = False',
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "★合意の名簿を、記事を直す道具とずらす★"
               "（★2AIが決めた直しが記事に届かないのに、"
               "誰も気づかない・実際に9日間そうだった★）",
        # ★この守りが直したことを証明する案件★
        "issues": [614],
        "file": "scripts/repair_journal.py",
        "before": '               "drop_section", "drop_row")',
        "after": '               "drop_section")',
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★別の段の答えでも免除する★"
               "（★投稿欄の失敗を、値を読む免除で迂回できてしまう★）",
        "file": "scripts/page_reading.py",
        "before": '    if rec.get("stage") != stage:',
        "after": '    if False:',
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★根拠の範囲が何か所あっても通す★"
               "（★2AIが似た別の表から拾ってきても分からなくなる★）",
        "file": "scripts/page_reading.py",
        "before": '        if n > 1:',
        "after": '        if False:',
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★控えに無い箱まで免除する★"
               "（★1つ免除したら、あとから足された投稿欄も通ってしまう★）",
        "file": "scripts/page_reading.py",
        "before": '        if not now <= want:',
        "after": '        if False:',
        "run": ["scripts/page_reading.py"],
    },
    {
        # ★★2026-09-14に、この守り自体をやめた（台帳#662）★★
        #   「ページ全体の指紋」は、取るたびに csrf-token が変わる相手では
        #   ★2AIが正しく判断しても二度と使えない鍵★だった（自分で測って確認）。
        #   ★この壊し方は「使わないと決めた答え」のほうへ付け替えた★＝
        #   あちらは指紋が合うときだけ効かせる作りのままで、そこは正しい。
        "why": "★「このページは使わない」という答えを、ページが変わっても"
               "そのまま効かせる（★別の中身になったページにも効き続ける★）",
        "file": "scripts/page_reading.py",
        "before": '        if _text_sha(raw) != str(rec.get("text_sha256")):',
        "after": '        if False:',
        "run": ["scripts/page_reading.py"],
    },
    {
        "why": "★読めなかったことを、型ではなく文章だけで投げる★"
               "（★問いを作る側が文中の語句を探すので、"
               "新しい失敗は名簿に載るまで問いにならない★）",
        "file": "scripts/read_failure.py",
        "before": '        if stage not in STAGES:',
        "after": '        if False:',
        "run": ["scripts/read_failure.py"],
    },
    {
        "why": "★名鑑の一覧を読めなかったことを数えない★"
               "（★票がそろうと記録から消えるので、"
               "『2件は読めた・3件目は一覧が壊れていた』でも『全部』になる★）",
        "file": "scripts/add_machine_run.py",
        "before": '         if v.get("state") in ("CATALOG_UNHEALTHY", "AMBIGUOUS_CANDIDATES")],',
        "after": '         if v.get("state") in ()],',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★同じ名前の昔の機種が一覧にあると、自分のDMMのページまで読まない★",
        "file": "scripts/add_machine_run.py",
        "before": '    settle_own_dmm_page(fr["results"], slug, _log)',
        "after": '    pass',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★一覧の候補が複数のとき、番号が違うDMMのページでも自分のページにする★",
        "file": "scripts/add_machine_run.py",
        "before": '           if _dmm_machine_id(u) and f"dmm_{_dmm_machine_id(u)}" == slug}',
        "after": '           if _dmm_machine_id(u) and _dmm_machine_id(u) != "312"}',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★ほかの名鑑の候補に自分のDMMのページが混じると、その名鑑を読めたことにする★",
        "file": "scripts/add_machine_run.py",
        "before": '    v = (results or {}).get("dmm-ptown") or {}',
        "after": '    v = next((x for x in (results or {}).values() if x.get("state") == "AMBIGUOUS_CANDIDATES"), {})',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★育成の見送り判定の「出典の顔ぶれ」に、同じ名前の昔の機種がいると自分のDMMのページを数えない★",
        "file": "scripts/grow_machine.py",
        "before": '        _amr_fs.settle_own_dmm_page(fr.get("results"), str(machine.get("slug") or ""))',
        "after": '        pass',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★取れなかったページの記録を、早く終わる道より後ろに置く★"
               "（★2件を下回った機種では、判定も2AIへの問いも作られない★）",
        "file": "scripts/add_machine_run.py",
        "before": '        _mark_unread(got, _drop, "取れない・転送される", _log)',
        "after": '        _mark_unread(got, set(), "取れない・転送される", _log)',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★読めなかった出典の知らせを、12件の上限で落とす★"
               "（★いちばん材料が足りない機種でだけ消える★）",
        "file": "scripts/build_new_article.py",
        "before": """    _INCOMPLETE = ("下位ページを全部は並べられませんでした",
                   "読めなかった出典があります")""",
        "after": """    _INCOMPLETE = ("下位ページを全部は並べられませんでした",)""",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★取れなかった出典を「全部そろった」の判定から落とす★"
               "（★外したあとの残りだけを数えると、3件のうち1件が"
               "取れなくても『読む先（全部）』と書く・Codexの指摘★）",
        "file": "scripts/add_machine_run.py",
        "before": '    got["all_urls_complete"] = not _url_bad and not got.get("unread")',
        "after": '    got["all_urls_complete"] = not _url_bad',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★出典が取れなかったことを、2AIへの問いに出さない★"
               "（★残った出典だけで『全部読んだ』ことにされる★）",
        "file": "scripts/build_new_article.py",
        "before": '    ("読めなかった出典があります",',
        "after": '    ("読めなかった出典がありますXX",',
        "run": ["scripts/add_machine_run.py", "scripts/build_new_article.py"],
    },
    {
        "why": "★URLが1本でもあれば「全部そろった」と数える★"
               "（★失敗しても本体URLは返るので、本文なし・上限超過でも"
               "『読む先（全部）』という嘘が出る・Codexの指摘★）",
        "file": "scripts/add_machine_run.py",
        "before": '    got["all_urls_complete"] = not _url_bad',
        "after": '    got["all_urls_complete"] = bool(got["all_urls"])',
        "run": ["scripts/add_machine_run.py", "scripts/grow_machine.py"],
    },
    {
        "why": "★問いの中で無条件に『読む先（全部）』と書く★"
               "（★『全部ではありません』と同居して矛盾する・Codexの指摘★）",
        "file": "scripts/build_new_article.py",
        "before": '        lines.append(("読む先（全部）: " if complete else',
        "after": '        lines.append(("読む先（全部）: " if True else',
        # ★試験の置き場所と、走らせる先をそろえる★（2026-09-08）
        #   ★81本の通し試験は add_machine_run の自己試験にある★ので、
        #   そちらも走らせないと、この壊し方は捕まらない。
        "run": ["scripts/build_new_article.py",
                "scripts/add_machine_run.py"],
    },
    {
        "why": "★『読む先が全部ではない』を、ほかの問題と同じ列に置く★"
               "（★12件の上限で落ちて、いちばん材料が足りない機種で"
               "『全部読んだ前提』にさせる・Codexの指摘★）",
        "file": "scripts/build_new_article.py",
        "before": "    for p in (_first + _rest):",
        "after": "    for p in (_rest + _first):",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★そろっていなくても『読む先（全部）』と書く★"
               "（★嘘をつくと、2AIが探すのをやめる・Codexの指摘★）",
        "file": "scripts/grow_machine.py",
        "before": '                         + ("（全部）" if complete else',
        "after": '                         + ("（全部）" if True else',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★2AIへ渡す読む先を、本体ページだけに戻す★"
               "（★狙い目・期待値・ヤメ時は下位ページにしかない＝"
               "全機種で狙い目が空欄のままになる・2026-09-08★）",
        "file": "scripts/add_machine_run.py",
        "before": "                out += add",
        "after": "                pass",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★下位ページの一覧が読めなくても黙って進む★"
               "（★狙い目の載ったページを丸ごと落としたことに誰も気づかない★）",
        "file": "scripts/add_machine_run.py",
        "before": ('                _note("下位ページを全部は並べられませんでした"\n'
                   '                      f"（{u}／{why}）")'),
        "after": '                pass',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★2AIへ回すぶんを受け取らずに捨てる（代入の段）★"
               "（★`detail=True` も質問を作る関数もソースに残るので、"
               "ソースを見る試験では気づけない・Codexの指摘★）",
        "file": "scripts/add_machine_run.py",
        "before": ('            _rv_review = list(_rvd.get("review") or [])'
                   '   # ★上で空に用意済み★'),
        "after": "            _rv_review = []",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★2AIへ回すぶんを、先頭1件だけにする★"
               "（★1件でも届けば緑、にしていると残りが黙って消える★）",
        "file": "scripts/add_machine_run.py",
        "before": "    out[\"ask_2ai\"] += review_questions(_rv_review)",
        "after": "    out[\"ask_2ai\"] += review_questions(_rv_review[:1])",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★育成が3回の判断を通さずに台帳へ積める★"
               "（★運営者の指示「人に頼らないで・どうしてもの場合だけ報告」が、"
               "書いた人の注意力しだいになる★・2026-09-08）",
        "file": "scripts/grow_machine.py",
        "before": "    if _n < STUCK_ASK_LIMIT and _u < STUCK_UNREAD_LIMIT:",
        "after": "    if False:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★リセットの天井が2つある機種で、見出しを区別しない★"
               "（★監査36に重複と判定されて永久に検索へ載らない＝"
               "本日導入・人気12位の機種で実際に書き込みが取り消された・罠㊺★）",
        "file": "scripts/build_new_article.py",
        "before": ('                if _rs_same.count(kind) > 1 '
                   'and _rs_d.get(id(c)):'),
        "after": "                if False:",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★ラベルの括弧を、末尾のものしか落とさない★"
               "（★実データで本物のラベル7件が違反になり、"
               "基準値が書き直せなくなる＝台帳#586そのものに戻る★）",
        "file": "scripts/style_check.py",
        "before": '_PAREN_RUN = re.compile(r"[（(【][^）)】]*[）)】]")',
        "after": '_PAREN_RUN = re.compile(r"[（(【][^）)】]*[）)】]\\s*$")',
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★台帳へ積むとき、控えではなく呼ぶ側の申告を信じる★"
               "（★3回目ですと書くだけで積める＝3回の判断の証明にならない★"
               "・Codexの指摘）",
        "file": "scripts/grow_machine.py",
        "before": "    _n = _stuck_count(slug)",
        "after": "    _n = STUCK_ASK_LIMIT",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★名前から壊し方を探すときの数え方を1つずらす★"
               "（★頼んだのとは違う壊し方を動かして「合格」と答え、"
               "台帳を誤った証拠で閉じた・2026-09-08に実際にやった★）",
        "file": "scripts/mutation_check.py",
        # ★文字列を分ける★＝そのまま書くと、この行自身が目印に当たって
        #   「目印が2件」になり、壊し方が動かせなくなる（罠⑦＝自己参照）。
        "before": ("    hits = [(i, m) for i, m in enum" + "erate(MUTATIONS, 1)"),
        "after": "    hits = [(i, m) for i, m in enum" + "erate(MUTATIONS)",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★頼んだ壊し方と違うものが動いても通す★"
               "（★guard_proven の存在意義そのものが崩れる＝"
               "『機械が実際に壊して確かめる』が嘘になる★）",
        "file": "scripts/recheck.py",
        "before": "    if ran != why_text:",
        "after": "    if False:",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★gitが答えなかったときに聞き直さない★"
               "（★一時的な失敗のたびに「読めなかった」が積み上がる・"
               "運営者の指摘 2026-09-08★）",
        "file": "scripts/task_guard.py",
        "before": "    for _w in GIT_RETRY_WAITS:",
        "after": "    for _w in []:",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★聞き直しても駄目だったことを黙って「変更なし」にする★"
               "（★fail-open＝未コミットのコードで公開処理が走る★）",
        "file": "scripts/task_guard.py",
        "before": ('    if rc != 0:\n'
                   '        return [], f"git status が失敗しました'
                   '（{_tries}回聞き直しました）"'),
        "after": '    if rc != 0:\n        return [], ""',
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★同定の根拠が消えても2AIへ回さない★"
               "（★相手のサイトが題に正式名を入れると根拠の検査を通らない＝"
               "2AIの判断の土台が消えたまま黙って通る・Codexの指摘1★）",
        "file": "scripts/confirmed_values.py",
        "before": "                    if _p not in now_text:",
        "after": "                    if False:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確かめ直しで引用・根拠が消えたら、2AIへ回さず止める★"
               "（★なな徹の作り替えで正しい確定値の更新が止まった・2026-11-24の運営者判断の逆戻り★）",
        "file": "scripts/confirmed_values.py",
        "before": "            except SourceChanged as e:",
        "after": "            except ZeroDivisionError as e:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★機械が同定できないページで同定の根拠が消えたら、2AIへ回さず止める★"
               "（★なな徹の「機種名：」の行が消えた形・2026-11-24 Codexの指摘5★）",
        "file": "scripts/confirmed_values.py",
        "before": ("            raise SourceChanged(\n"
                   "                f\"同定の根拠がそのページに見当たりません"),
        "after": ("            raise ConfirmedError(\n"
                  "                f\"同定の根拠がそのページに見当たりません"),
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★控えの根拠の文が空（こちらの記録の欠け）でも止めず、出典の変化として2AIへ回す★"
               "（2026-11-24 Codexの指摘4）",
        "file": "scripts/confirmed_values.py",
        "before": "            if _ov0 and (not page_form(_ov0.get(\"proof\"))\n",
        "after": "            if _ov0 and (False\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★引用か根拠が消えた値を、新台の初公開で材料から外さない★"
               "（★出典が訂正済みの古い値がその晩はじめて読者に出る・2026-11-24 Codexの指摘1★）",
        "file": "scripts/confirmed_values.py",
        "before": "                gone.append(field)\n                continue\n            except Exception",
        "after": "                continue\n            except Exception",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★合流で、引用か根拠が消えた項目を飛ばさない★（2026-11-24 Codexの指摘1・2回目の指摘3）",
        "file": "scripts/confirmed_values.py",
        "before": "        if field in _skip:\n            continue",
        "after": "        if False:\n            continue",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★育成で、引用か根拠が消えた項目も合流させる★"
               "（★出典が変わった値が、まだ載っていない欄に初めて入る・2026-11-24 Codexの2回目の指摘1★）",
        "file": "scripts/grow_machine.py",
        "before": '        _added = _cv.merge_into(mat, slug, skip=_rv_gone, rows=_rv.get("rows"))',
        "after": "        _added = _cv.merge_into(mat, slug, skip=())",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★新台の初公開で、引用か根拠が消えた項目も合流させる★"
               "（★出典が訂正済みの古い値がその晩はじめて読者に出る・2026-11-24 Codexの指摘1★）",
        "file": "scripts/add_machine_run.py",
        "before": '        _added = _cv.merge_into(mat, out["slug"], skip=_rv_gone, rows=_rvd.get("rows"))',
        "after": '        _added = _cv.merge_into(mat, out["slug"], skip=())',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★育成で、書く直前に初めて消えた項目を数えない（合流させないはずの値が初めて載る）★"
               "（2026-11-24 Codexの3回目の指摘1）",
        "file": "scripts/grow_machine.py",
        "before": "                  & set((first or {}).get(\"cv_added\") or []))\n",
        "after": "                  & set())\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★確かめ直しで、題が変わって機械が同定できなくなった出典を2AIへ回さず止める★"
               "（2026-11-24 Codexの3回目の指摘3）",
        "file": "scripts/confirmed_values.py",
        "before": "            raise SourceChanged(\n                f\"そのページは「{name}」のページだと確かめられません",
        "after": "            raise ConfirmedError(\n                f\"そのページは「{name}」のページだと確かめられません",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★合流が控えを読み直す（確かめている間に足された値が、確かめずに入る）★"
               "（2026-11-24 Codexの4回目の指摘2）",
        "file": "scripts/confirmed_values.py",
        "before": "    for field, rec in (for_slug(slug) if rows is None else rows).items():",
        "after": "    for field, rec in for_slug(slug).items():",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確かめ直しで、出典の直下の根拠か理由が欠けた控えを止めずに2AIへ回す★"
               "（2026-11-24 Codexの4回目の指摘3）",
        "file": "scripts/confirmed_values.py",
        "before": "                         or not page_form((src or {}).get(\"identity_proof\"))\n",
        "after": "",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★育成で、見送った値がある回も反映済みの指紋を控える（出典が戻っても拾い直さない）★"
               "（2026-11-24 Codexの6回目の指摘2）",
        "file": "scripts/grow_machine.py",
        "before": "            out[\"cv_used\"] = \"\"\n",
        "after": "            pass\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成で、合流0件でも使わない控えの取得失敗で止める（関係ない更新が止まる）★"
               "（2026-11-24 Codexの6回目の指摘1）",
        "file": "scripts/grow_machine.py",
        "before": "        _rv_bad = _cv.used_invalid(_rv, _added)\n",
        "after": "        _rv_bad = list(_rv.get(\"invalid\") or [])\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★新台で、合流0件でも使わない控えの取得失敗で止める（関係ない公開が止まる）★"
               "（2026-11-24 Codexの6回目の指摘1）",
        "file": "scripts/add_machine_run.py",
        "before": "        _rv_bad = _cv.used_invalid(_rvd, _added)\n",
        "after": "        _rv_bad = list(_rvd.get(\"invalid\") or [])\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★invalid の持ち主を名前の前方一致で推す（似た名前の別の項目に付ける）★"
               "（2026-11-24 Codexの8回目の指摘1）",
        "file": "scripts/confirmed_values.py",
        "before": "            ng_owner[_i] = field         # ★この項目のぶん★",
        "after": "            ng_owner[_i] = next((f for f in rows if ng[_i].startswith(f\"{slug} / {f}: \")), field)  # ★この項目のぶん★",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★書く直前の確かめ直し用の取り置き外しが、その機種の出典を外さない★"
               "（2026-11-24 Codexの8回目の指摘2）",
        "file": "scripts/confirmed_values.py",
        "before": "        return sum(1 for u in urls if u and _nmw._CACHE.pop(u, None) is not None)\n",
        "after": "        return 0\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★育成の書く直前の確かめ直しで、出典の取り置きを外さない（古いページで通る）★"
               "（2026-11-24 Codexの8回目の指摘2）",
        "file": "scripts/grow_machine.py",
        "before": "        _cv.forget_cached_sources(slug)\n        again = plan_one(",
        "after": "        again = plan_one(",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★周りの指紋の幅が読めない控えで、確かめ直し全体が例外で落ちる★"
               "（2026-11-24 Codexの9回目の指摘3）",
        "file": "scripts/confirmed_values.py",
        "before": "                    except (TypeError, ValueError, OverflowError):\n"
                  "                        ng.append(f\"{slug} / {field}: 控えの周りの指紋の幅が読めません\"",
        "after": "                    except ZeroDivisionError:\n"
                 "                        ng.append(f\"{slug} / {field}: 控えの周りの指紋の幅が読めません\"",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★見送りの印を「書く理由」にも数える（中身が同じでも記事を書き直す）★"
               "（2026-11-24 Codexの9回目の指摘2）",
        "file": "scripts/grow_machine.py",
        "before": "    if with_gone and _row.get(\"gone\"):\n",
        "after": "    if _row.get(\"gone\"):\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★書く直前に見送った項目がある回も、反映済みの指紋を控える（付けた印が消える）★"
               "（2026-11-24 Codexの8回目の指摘3）",
        "file": "scripts/grow_machine.py",
        "before": "        if not r.get(\"cv_gone\"):\n            remember_after_write(",
        "after": "        if True:\n            remember_after_write(",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★見送った項目があっても、控えが同じなら確かめ直しに来ない★"
               "（2026-11-24 Codexの7回目の指摘2）",
        "file": "scripts/grow_machine.py",
        "before": "    if with_gone and _row.get(\"gone\"):\n        return True\n",
        "after": "    if False:\n        return True\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★書けた回に見送った項目の印を外さない（毎日やり直す）★（2026-11-24 Codexの7回目の指摘2）",
        "file": "scripts/grow_machine.py",
        "before": "        _row.pop(\"gone\", None)      # ★見送った項目の印は",
        "after": "        pass      # ★見送った項目の印は",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★止める理由に、合流させていない項目の問題まで入れる★（2026-11-24 Codexの7回目の指摘1）",
        "file": "scripts/confirmed_values.py",
        "before": "            + [m for f in added for m in (by.get(f) or [])])\n",
        "after": "            + [m for f in by for m in (by.get(f) or [])])\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★育成の書く直前の確認で新しく出たお知らせを捨てる★（2026-11-24 Codexの6回目の指摘3）",
        "file": "scripts/grow_machine.py",
        "before": "        out[\"notes\"] = [n for n in (again.get(\"notes\") or [])\n",
        "after": "        out[\"notes\"] = [n for n in ([])\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成の書く直前の確認で新しく出た問いを捨てる★（2026-11-24 Codexの指摘2）",
        "file": "scripts/grow_machine.py",
        "before": "        if _key(q) not in seen:",
        "after": "        if False:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★取り消しの案内で項目名を詰める（末尾に空白のある別の項目を消す）★"
               "（2026-11-24 Codexの指摘3・3回目の指摘2）",
        "file": "scripts/confirmed_values.py",
        "before": "    if _SHELL_SAFE.fullmatch(slug) and _SHELL_SAFE.fullmatch(field):",
        "after": "    if slug.strip() and field.strip():",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★持ち越した控えに、今のページの指紋を書き足す★"
               "（★見張りが毎回自己一致して永久に通る・罠㉕★）",
        "file": "scripts/confirmed_values.py",
        "before": "    if _built_override:",
        "after": '    if src.get("identity_override"):',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★引用の周りではなく、また全文の指紋で合否を決める★"
               "（★出典ページの設置店の宣伝文に日付が入るので、確かめた値が"
               "1日で使えなくなる・実測11件中6件・台帳#585★）",
        "file": "scripts/confirmed_values.py",
        "before": '                    if ctx.get("quote") or ctx.get("proof"):',
        "after": "                    if False:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★引用の周りが変わっても何も言わない★"
               "（★引用は残っているのに節が『AT間』から『CZ間』へ移った、を"
               "見逃す＝見る場所を狭めた代わりの守りが消える★）",
        "file": "scripts/confirmed_values.py",
        "before": ("                        if (context_fingerprint("
                   "now_text, _q, _w)\n"
                   "                                != str(ctx.get(\"quote\")"
                   " or \"\")\n"
                   "                                or context_fingerprint("
                   "now_text, _p, _w)\n"
                   "                                != str(ctx.get(\"proof\")"
                   " or \"\")):"),
        "after": "                        if False:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★周りの指紋を持たない古い記録を、黙って通す★"
               "（★移行の道が fail-open になる＝確かめていないものが公開される★）",
        "file": "scripts/confirmed_values.py",
        "before": '                    elif old["text_sha256"] != now_sha:',
        "after": "                    elif False:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★引用の周りを見るとき、前後の文脈を捨てて引用そのものだけ見る★"
               "（★節の移動・断り書きの追加を見逃す★）",
        "file": "scripts/confirmed_values.py",
        "before": "        a = max(0, i - int(window))\n"
                  "        b = min(len(text), i + len(needle) + int(window))",
        "after": "        a = i\n        b = i + len(needle)",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★育てる側が2AIへ回すぶんを捨てる★"
               "（★review が黙って消え、出典の無関係な場所が動くだけで"
               "確定値が使えなくなる状態に戻る★）",
        "file": "scripts/grow_machine.py",
        "before": '            for _q in (_rv.get("review") or []):',
        "after": "            for _q in []:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★新台側が2AIへ回すぶんを捨てる★"
               "（★`ask_2ai` へ足さないと、その晩の2AIが判断し直す機会を失う★）",
        "file": "scripts/add_machine_run.py",
        "before": ('    out["ask_2ai"] += review_questions(_rv_review)'),
        "after": '    out["ask_2ai"] += review_questions([])',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★2AIへ回すぶんを、質問にせず捨てる★"
               "（★関数の中身を空にする＝配線は繋がったまま中身が消える★）",
        "file": "scripts/add_machine_run.py",
        "before": "    out = []\n    for r in (reviews or []):",
        "after": "    out = []\n    for r in []:",
        "run": ["scripts/add_machine_run.py"],
    },
    # ★★2026-09-18：「読み取りに失敗したものを、育成レーンで聞かない」を消した★★
    #   ★理由★＝同じ問いを作る場所が材料集めの直後（`blocking_problems` の手前）
    #   へ移り、こちらは★何も壊さない壊し方★になった。
    #   ＝守りが二重になったので、片方を壊しても試験は赤くならない（罠③）。
    #   ★本番の push の関所が実際に検知した★（「壊しても試験が赤くならない」）。
    #   ★役目は「★『読めなかった出典がある』を、止めるときだけ聞く形に戻す★」
    #   が引き継いでいる★（そちらは loop ごと消す壊し方）。
    #   ★元の記録★＝実測145回・誰にも聞かれず捨てられ、
    #   出典に書いてあるのに永久に検索へ載らなかった（2026-09-07）。
    {
        "why": "★材料に入っている答えを数えない★"
               "（★材料にボーナス確率があっても『足りないもの』に残り、"
               "質問は出ないのに毎日そう言い続ける★）",
        "file": "scripts/grow_machine.py",
        "before": "    if isinstance(mat, dict):\n"
                  '        if ((mat.get("adopted") or {}).get(key) '
                  'or {}).get("value"):\n'
                  "            return True",
        "after": "    if False:\n        pass",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★写しで `adopted` だけ複製し、入れ子は共有する★"
               "（★本物の天井の一覧が先に書き換わる★"
               "＝`adopted` を見る試験だけでは捕まらない）",
        "file": "scripts/grow_machine.py",
        "before": "            mat2 = _cp_q.deepcopy(mat)",
        "after": "            mat2 = dict(mat)\n"
                 '            mat2["adopted"] = dict(mat.get("adopted") or {})',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★答え済みの項目を「足りないもの」に並べ続ける★"
               "（★型を答えたのに『型が足りない』と毎日言い続ける★"
               "＝機種一覧の行は記事を書けた時しか変わらないため）",
        "file": "scripts/grow_machine.py",
        "before": "            if not (_LACK_FIELD.get(r)\n"
                  "                    and already_answered("
                  "mat2, slug, _LACK_FIELD[r]))]",
        "after": "            ]",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★写しを浅くする（deepcopy → copy）★"
               "（入れ子を共有して★本物の材料が先に書き換わり★、"
               "後段の合流が『追加なし』になって出典の取り直しまで通らない）",
        "file": "scripts/grow_machine.py",
        "before": "            mat2 = _cp_q.deepcopy(mat)",
        "after": "            mat2 = dict(mat)",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★質問を作るとき、控えを重ねた写しを渡さない★"
               "（答え済みのことを毎朝また聞き、"
               "2AIが同じ調べ物をやり直す＝本番のログで見つけた）",
        "file": "scripts/grow_machine.py",
        "before": "            _cv.merge_into(mat2, slug)",
        "after": "            pass",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★控えに答えがあっても、また聞く★"
               "（★本番はこの形★＝質問は確定値を材料に足すより前に走るので、"
               "毎朝、答え済みの質問を出し続ける）",
        "file": "scripts/grow_machine.py",
        "before": "        if already_answered(mat2, slug, _key):\n"
                  "            continue",
        "after": "        if False:\n            continue",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★控えを見ずに材料だけで判断する★"
               "（★質問は確定値を材料に足すより前に走る★ので、"
               "答えた直後にまた聞く）",
        "file": "scripts/grow_machine.py",
        "before": "    try:\n        rec = (_cv.for_slug(slug) or {})"
                  ".get(key) or {}\n"
                  "    except Exception:                     # noqa: BLE001\n"
                  "        return False\n"
                  "    return bool(rec.get(\"value\"))",
        "after": "    return False",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★足りないものを名指ししない★"
               "（2AIが何を読めばよいか分からなくなる）",
        "file": "scripts/grow_machine.py",
        "before": ('    lack = [_LACK_WORDS.get(r, r) '
                   'for r in (pd.get("reason_codes") or [])'),
        "after": "    lack = [] or [_LACK_WORDS.get(r, r) for r in []",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "保存名の案内を出さない（台帳#464の再発）",
        "file": "scripts/backup_guard.py",
        "before": '        findings.append("allowlist:リスト外" + hint)',
        "after": '        findings.append("allowlist:リスト外")',
        "run": ["scripts/backup_guard.py"],
    },
    # ─── 2026-08-27・機械割の範囲を設定別の値から書く ───────────
    {
        "why": "★読めない値を黙って飛ばす（残った値だけで範囲を作る）★",
        "file": "scripts/page_decision.py",
        "before": "            return None               "
                  "# ★読めない値が1つでもあれば作らない★",
        "after": "            continue",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★設定1つだけでも「範囲」と書く（同じ値を2度並べる）★",
        "file": "scripts/page_decision.py",
        "before": "    if len(nums) < 2:",
        "after": "    if len(nums) < 1:",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★範囲を検索の濃さにも数える（同じ表から2件＝水増し）★",
        "file": "scripts/page_decision.py",
        "before": '    if count_confirmed and "payout_range" not in got:',
        "after": '    if "payout_range" not in got:',
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "★設定別の出玉率が基本スペックに出ることを忘れる"
               "（判定書が未確認と言い、記事が書く）★",
        "file": "scripts/page_decision.py",
        "before": '            if c == "payout_rate":',
        "after": "            if False:",
        "run": ["scripts/page_decision.py", "scripts/recheck.py"],
    },
    # ─── 2026-08-27・台帳#485 待ち行列の新台へ記録できるか ───────
    {
        "why": "★空のURLも当てる（DMM待ちの機種へ誤って結び付く）★",
        "file": "scripts/pending_machines.py",
        "before": "    if not want:\n        return None\n    for it in",
        "after": "    for it in",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列を鍵で探す形へ戻す"
               "（2AIが決めた値を新台へ一件も記録できない）★",
        "file": "scripts/confirmed_values.py",
        "before": "        _hit = _pm.find_by_url(_pm.load(), official_url)",
        "after": "        _hit = (_pm.load().get(\"items\") or {}).get(official_url)",
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-08-27・台帳#487 節の外（表・要約・リード文）を直せる ───
    {
        "why": "★節の外を数え直しに入れない"
               "（表の数値が消えても素通りする）★",
        "file": "scripts/decide_now.py",
        # ★目印は前の行ごと取る★（字下げ違いの同じ行に部分一致するため）
        "before": "        elif kind in OUTSIDE_KINDS:",
        "after": "        elif False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": ("★部分置換の検査を、指定した範囲だけで済ませる"
                "（数値を含まない書き換えで係り先を黙って変えられる）★"),
        "file": "scripts/decide_now.py",
        "before": "    s, t = _unit_of(e, i, j)",
        "after": "    s, t = (i, j)",
        "run": ["scripts/decide_now.py"],
    },
    # ─── 2026-09-11・台帳#514／#640 書く直前の関門 ───
    {
        "why": ("★担当も合意も確かめずに記事を書き換えられる"
                "（関門は在るのに、書く側が呼んでいない）★"),
        "file": "scripts/decide_now.py",
        "before": "    if apply_it and guard:",
        "after": "    if False:",
        "run": ["scripts/decide_now.py"],
        "issues": [514, 640],
    },
    {
        "why": ("★前日の担当記録を今日の担当と見なす"
                "（古い記録が残っているだけで、毎朝のタスクが止まる）★"),
        "file": "scripts/task_guard.py",
        "before": '        if e.get("run_date") != _today():',
        "after": "        if False:",
        "run": ["scripts/decide_now.py"],
        "issues": [514, 640],
    },
    {
        "why": ("★合意（AGREED）を通らずに記事を書けるようにする"
                "（--decision なしで担当を取れば素通りできた）★"),
        "file": "scripts/decide_now.py",
        "before": "    if not _fid:",
        "after": "    if False:",
        "run": ["scripts/decide_now.py"],
        "issues": [514, 640],
    },
    {
        "why": ("★関門がいつでも断る"
                "（読者に誤りは出ないが、毎朝のタスクが1機種も直せなくなる）★"),
        "file": "scripts/decide_now.py",
        "before": '        return f"まだ書いてよい状態ではありません: {e}"\n    return ""',
        "after": '        return f"まだ書いてよい状態ではありません: {e}"\n    return "いつでも断ります"',
        "run": ["scripts/decide_now.py"],
        "issues": [514, 640],
    },
    {
        "why": ("★担当が無くても書けるようにする"
                "（holder_of が None でも通す）★"),
        "file": "scripts/task_guard.py",
        "before": "    return got[0] if len(got) == 1 else None",
        "after": '    return got[0] if got else {"task": "update-machine", "repairing": False}',
        "run": ["scripts/decide_now.py"],
        "issues": [514, 640],
    },
    {
        "why": "★部分置換で、同じ文字が2か所にあっても直す★",
        "file": "scripts/decide_now.py",
        "before": "    if len(hit) > 1:",
        "after": "    if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★部分置換で、一文をまたぐ指定を許す★",
        "file": "scripts/decide_now.py",
        "before": '    if any(ch in _UNIT_END for ch in b[:-1]):',
        "after": "    if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★書き戻す欄を取り違える（隣の欄を壊す）★",
        "file": "scripts/decide_now.py",
        "before": ("        d[\"factTable\"][i1][i2] = "
                   "_put(d[\"factTable\"][i1][i2])"),
        "after": ("        d[\"factTable\"][i1][0] = "
                  "_put(d[\"factTable\"][i1][i2])"),
        "run": ["scripts/decide_now.py"],
    },
    # ─── 2026-08-27・Codexのレビュー（更新タスク）で塞いだ穴 ────
    {
        "why": "★同じ文字が2か所にあっても場所を言わせない"
               "（表を直す決定が本文を変える）★",
        "file": "scripts/decide_now.py",
        "before": "            if len(spots) > 1:",
        "after": "            if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★機種の名前を検査しない（置き場の外を書き換えられる）★",
        "file": "scripts/decide_now.py",
        "before": "    if not _SLUG_OK.fullmatch(s):",
        "after": "    if False:",
        "run": ["scripts/decide_now.py"],
    },
    # ─── 2026-08-27・Codexのレビュー（記録・育成）────────────────
    {
        "why": "★封をした判定を、合意のときに取り直さない"
               "（答えを見てから書き換えられる＝2AI一致が自己申告）★",
        "file": "scripts/repair_journal.py",
        "before": "    if _now != _want:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★決まらなかった回のあと、はじめへ戻さない"
               "（2回目に入れず、その件が永久に止まる）★",
        "file": "scripts/repair_journal.py",
        "before": '    rec["state"] = "DETECTED"',
        "after": "    pass",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★記事の指紋なしでも記録できる"
               "（後段の照合が丸ごと働かない）★",
        "file": "scripts/repair_journal.py",
        "before": '    if len(str(source_sha256 or "")) != 64:',
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★壊れた記録を黙って外す"
               "（途中の直しが一覧から消えて誰も気づけない）★",
        "file": "scripts/repair_journal.py",
        # ★一覧に出さない形に壊す★（それが本当の穴の姿）
        #   ★直す前は `_broken` の行を狙っていた★ので、
        #   中身が空になるだけで BROKEN としては出続け、
        #   守りが効いたままなのに「守られていない」と報告された。
        "before": '            out.append({"state": "BROKEN", '
                  '"finding_id": n[:-5],\n'
                  '                        "slug": "", "check": "", "quote": "",\n'
                  '                        "_broken": '
                  'f"{type(e).__name__}: {str(e)[:80]}"})',
        "after": "            pass",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★判定書が壊れた機種を黙って外す"
               "（その機種だけ永久に育たない）★",
        "file": "scripts/grow_machine.py",
        "before": "            if broken is not None and \"判定書が壊れています\" in prob:",
        "after": "            if False:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★合意した操作と、当てる操作を突き合わせない"
               "（無害な合意を別の書き換えの許可証にできる）★",
        "file": "scripts/decide_now.py",
        "before": "    _b = _agreement_problem(slug, dec)",
        "after": "    _b = None",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★合意が、打ち直した操作の配列を受け取る"
               "（決定ファイルと結び付かない）★",
        "file": "scripts/repair_journal.py",
        "before": "    elif isinstance(ops, list):",
        "after": "    elif False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★何もしていない完了に印を付けない"
               "（作業0件の正常終了を誰も数えられない）★",
        "file": "scripts/task_guard.py",
        "before": '        e["no_work"] = not _mine',
        "after": '        e["no_work"] = False',
        "run": ["scripts/task_guard.py"],
    },
    # ─── 2026-08-27・Codexの2回目（作った守り自体の穴）────────────
    {
        "why": "★場所を種類でしか数えない"
               "（同じ本文に同じ行が2つあると先頭が黙って変わる）★",
        "file": "scripts/decide_now.py",
        "before": '        got += ["本文" for x in (sec.get("body") or []) '
                  "if x == before]",
        "after": '        got += ["本文"] if any(x == before '
                 'for x in (sec.get("body") or [])) else []',
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★記録が読めないときに通す（合意の検査を丸ごと外せる）★",
        "file": "scripts/decide_now.py",
        "before": "    if _bk:",
        "after": "    if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★指摘された一文を触らない決定でも合意できる"
               "（押し切ったのに直っていない件ができ、誰も直せなくなる）★",
        "file": "scripts/repair_journal.py",
        "before": "        if not _touch:",
        "after": "        if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★検査が落ちていなくても、押し切った件を開け直せる"
               "（合格した直しを、あとから開け直せてしまう）★",
        "file": "scripts/repair_journal.py",
        "before": "    if rec.get(\"state\") in _after and _recheck_failing(rec):",
        "after": "    if rec.get(\"state\") in _after:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★判断していないのに回数を数える"
               "（封もCodexもせずに3回呼べば人へ回せる）★",
        "file": "scripts/repair_journal.py",
        "before": '    elif rec.get("state") != "CODEX_RECEIVED":',
        "after": "    elif False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★決定ファイルの指紋が空でも通す"
               "（同じ記事を見て作られたかを確かめない）★",
        "file": "scripts/repair_journal.py",
        "before": "    if not _s:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★形が正しければ中身を見ない"
               "（空の記録・知らない版が黙って一覧から消える）★",
        "file": "scripts/repair_journal.py",
        "before": "        _why = _broken_why(rec)",
        "after": '        _why = ""',
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★何もしていない印を、その日全体で数える"
               "（別のタスクが書いた日は見落とす）★",
        "file": "scripts/task_guard.py",
        "before": '                 if r.get("task") == task '
                  'and r.get("date") == _today()]',
        "after": '                 if r.get("date") == _today()]',
        "run": ["scripts/task_guard.py"],
    },
    # ─── 2026-08-27・Codexの3回目（骨組み・指紋・判断者）─────────
    {
        "why": "★判断者を件数だけで見る（同じ名前2つでも2AI扱い）★",
        "file": "scripts/decide_now.py",
        "before": "    if not isinstance(by, list) or "
                  "len({str(x).strip().lower()\n"
                  "                                        for x in by "
                  "if str(x).strip()}) < 2:",
        # ★件数だけで見る形（同じ名前2つでも通る）★
        "after": "    if not isinstance(by, list) or "
                 "len([str(x).strip().lower()\n"
                 "                                        for x in by "
                 "if str(x).strip()]) < 2:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★記事の指紋を必須にしない（いつの記事への判断か分からない）★",
        "file": "scripts/decide_now.py",
        "before": "    if len(_s) != 64 or any(c not in "
                  '"0123456789abcdef" for c in _s.lower()):',
        "after": "    if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★合意の指紋を操作だけにする"
               "（あとから numbers_removed を足して免除できる）★",
        "file": "scripts/repair_journal.py",
        "before": "                 ops=ops, ops_sha256=decision_digest(_dec_raw),",
        "after": "                 ops=ops, ops_sha256=ops_digest(ops),",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★Codexへ渡した材料の指紋を必須にしない★",
        "file": "scripts/repair_journal.py",
        "before": "    if len(_m) != 64 or any(c not in "
                  '"0123456789abcdef" for c in _m.lower()):',
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★段階ごとの必須欄を見ない（中身が空の合意が健康扱い）★",
        "file": "scripts/repair_journal.py",
        "before": "    _need = {",
        # ★{} or {…} は元の辞書のまま★＝何も壊れない（実際にそうなっていた）
        "after": "    _need = {} and {",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★合意の指紋に「誰が決めたか」を入れない"
               "（合意後に判断者を書き換えられる）★",
        "file": "scripts/repair_journal.py",
        "before": '                 "decided_by")',
        "after": "                 )",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★決定ファイルの判断者と突き合わせない"
               "（記録と決定で誰が決めたかが食い違う）★",
        "file": "scripts/repair_journal.py",
        "before": "        if not _same_deciders(_dec_raw.get"
                  '("decided_by"), decided_by):',
        "after": "        if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★言い回しが変わっても2AIに聞かない"
               "（意味の反転が黙って通る）★",
        "file": "scripts/decide_now.py",
        "before": '            if _wording(a["before"]) != _wording(a["after"]):',
        "after": "            if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★理由が空でも通す（2AIが判断した記録が残らない）★",
        "file": "scripts/decide_now.py",
        "before": "                if len(_mw) < 15:",
        "after": "                if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★行き詰まったら、2AIに聞かずすぐ人へ回す"
               "（人が来るまで止まったまま）★",
        "file": "scripts/grow_machine.py",
        "before": "    if n < STUCK_ASK_LIMIT:",
        "after": "    if False:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★うまく育っても回数を0に戻さない"
               "（昔の失敗を数え続け、すぐ人へ回す）★",
        "file": "scripts/grow_machine.py",
        "before": "        _stuck_clear(slug)\n"
                  '        return {"do": "ok"}',
        "after": '        return {"do": "ok"}',
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★設定示唆の注記を、材料に保存された古い一覧から決める"
               "（6段すべて載せている表に「掲載していません」と書く）★",
        "file": "scripts/build_new_article.py",
        "before": '        un = _missing_labels(material, got["value"], key)',
        "after": '        un = material.get("setting_labels_unconfirmed") or []',
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★ボーナス確率の表の注記も、古い一覧から決める"
               "（載せている設定を「載せていない」と書く）★",
        "file": "scripts/build_new_article.py",
        "before": '        _un_bp = _missing_labels(material, _bp["value"], "bonus_prob")',
        "after": '        _un_bp = material.get("setting_labels_unconfirmed") or []',
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★設定の名簿が無いとき、項目をまたいだ古い一覧で代用する"
               "（この表に無い設定を、少なく言う側に外れる）★",
        "file": "scripts/build_new_article.py",
        "before": '        if material.get("setting_labels_unconfirmed") is not None:',
        "after": "        if False:",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★記事に触っていないコミットにも照合を求める"
               "（対話セッションの直しが push できず、夜の手当てが届かない）★",
        "file": "scripts/pre_push_check.py",
        "before": "        if p.startswith(\"assets/data/machine-details/\") \\",
        "after": "        if True or p.startswith(\"assets/data/machine-details/\") \\",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★関所が自分の出力の文字の扱いを固定しない"
               "（Windowsの既定では合格の記号が書けず、"
               "検査が通っているのに push が拒否される）★",
        "file": "scripts/pre_push_check.py",
        "before": '        _s.reconfigure(encoding="utf-8", errors="replace")',
        "after": "        pass",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★読者に出ない項目まで「材料あり」と数える"
               "（中身ゼロのページが黙って公開される）★",
        # ★この守りが直したことを証明する案件★（2026-09-08）
        "issues": [497],
        "file": "scripts/add_machine_run.py",
        "before": "           if _cv.topic_of(k)}",
        "after": "           if k != \"model_code\"}",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★写している間に消えたファイルで、写しごと失敗する"
               "（同時に別の作業をしていると、試験が丸ごと落ちる）★",
        "file": "scripts/publish_new_machine.py",
        "before": "    except FileNotFoundError:\n        return dst",
        "after": "    except ZeroDivisionError:\n        return dst",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★重複として通した消し方が、同じ文を全部消せる"
               "（数値の無い事実が記事から丸ごと消える）★",
        "file": "scripts/decide_now.py",
        "before": "        if _have - _n < 1:",
        "after": "        if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★合図を確かめずに「自分のサーバー」と言う"
               "（同時に動かすと、他人の応答を自分のものと数える）★",
        "file": "scripts/render_check.py",
        "before": "        if nonce in _read(log_path):",
        "after": "        if True:",
        "run": ["scripts/render_check.py"],
    },
    {
        "why": "★新しい枝を送るとき、範囲の始まりに「向こうに無い」を使う"
               "（git が読めず、その push を一切検査できない）★",
        "file": "scripts/pre_push_check.py",
        "before": "            out.append(local_sha)"
                  "          # 新しい枝＝そのコミットまで全部",
        "after": "            out.append(f\"{remote_sha}..{local_sha}\")",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★消す先を毎回もとの記事から探す"
               "（同じ「消す」を2件並べると、2件やったと報告して1件しか消さない）★",
        "file": "scripts/decide_now.py",
        "before": "            _sp = drop_spot(d, a[\"text\"], used=_used_drop)",
        "after": "            _sp = drop_spot(d, a[\"text\"])",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★消してよいかを、別の入れ物の重複で数える"
               "（別条件の事実を、よその節の重複を根拠に消せる）★",
        "file": "scripts/decide_now.py",
        "before": "    body = ((d.get(\"sections\") or [])[si] or {}).get(\"body\") or []\n"
                  "    return sum(1 for x in body if x == text)",
        "after": "    return sum(1 for sec in (d.get(\"sections\") or [])\n"
                 "               for x in (sec.get(\"body\") or []) if x == text)",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★締切ちょうどを「まだ来ていない」と読む（1分ぶん取りこぼす）★",
        "file": "scripts/task_guard.py",
        "before": "    return now >= dl",
        "after": "    return now > dl",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★相談のときに締切を見ない（締切を越えて相談し続ける）★",
        "file": "scripts/task_guard.py",
        "before": "    if past_deadline(_dl, now_hhmm):",
        "after": "    if False:",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★締切を時刻の文字だけで比べる"
               "（夜11時半のタスクが、朝7時20分の締切を"
               "「もう過ぎた」と判定して、毎晩30分なにもできない）★",
        "file": "scripts/task_guard.py",
        "before": "    if now_evening and not dl_evening:",
        "after": "    if False and not dl_evening:",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★朝に、前の晩の締切を「まだ来ていない」と読む"
               "（締切が効かなくなり、朝まで書き換え続ける）★",
        "file": "scripts/task_guard.py",
        "before": "    if (not now_evening) and dl_evening:",
        "after": "    if False and dl_evening:",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★同じ日に何度動いても数え続ける"
               "（2AIが検討していなくても人へ回る）★",
        "file": "scripts/grow_machine.py",
        "before": '    if add and rec.get("day") != today:',
        "after": "    if add:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★消すときに、数値を伏せた部分一致で見る"
               "（数値だけ違う行が残れば消せる）★",
        "file": "scripts/decide_now.py",
        "before": '                lost = [] if _dup_count(d, a["text"]) '
                  '>= 2 else nums',
        "after": '                lost = [] if _wording(a["text"]) '
                 'in _wording(raw) else nums',
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★2AIに基本情報表を見せない（食い違いに気づけない）★",
        "file": "scripts/decide_now.py",
        # ★2行まとめて置き換える★（1行だけ切ると構文エラーになり、
        #   「ただ落ちただけ」になって守りの証拠にならない）
        "before": "        \"factTable\": [list(r) for r in "
                  "(d.get(\"factTable\") or [])\n"
                  "                      if isinstance(r, (list, tuple))],",
        "after": "        \"factTable\": [],",
        "run": ["scripts/decide_now.py"],
    },

    # ─── 2026-08-30・一覧の狙い目を既定表示にそろえる（align_strategy）───
    {
        "why": "★一覧が交換率を名乗っていても数値を替える"
               "（呼び名と中身が食い違う・実測8機種）★",
        "file": "scripts/align_strategy.py",
        "before": "    named = rate_words(ck, strat)\n"
                  "    if named:",
        "after": "    named = rate_words(ck, strat)\n    if False:",
        "run": ["scripts/align_strategy.py"],
    },
    {
        "why": "★当たる枠が複数で値が割れていても、どれかを選んで書く★",
        "file": "scripts/align_strategy.py",
        "before": "        if len(vals) != 1:",
        "after": "        if False:",
        "run": ["scripts/align_strategy.py"],
    },
    {
        "why": "★もう既定の値になっている数値も書き換える"
               "（＝2回目に走らせると値が壊れる・2026-08-30に実測3機種）★",
        "file": "scripts/align_strategy.py",
        "before": "        if aligned:",
        "after": "        if False:",
        "run": ["scripts/align_strategy.py"],
    },
    {
        "why": "★区切りのモードを見ずに、全部の枠から値だけで探す"
               "（別のモードの枠に引き寄せられる）★",
        "file": "scripts/align_strategy.py",
        "before": '        here = [s for s in sl if s["mode"] and s["mode"] in seg]',
        "after": "        here = list(sl)",
        "run": ["scripts/align_strategy.py"],
    },
    {
        "why": "★「もう揃っている」と「まだずれている」が両方成り立っても書く"
               "（同じモードの中で値が交差していると古い数値が残る）★",
        "file": "scripts/align_strategy.py",
        "before": "        if cand and aligned:",
        "after": "        if False:",
        "run": ["scripts/align_strategy.py"],
    },
    {
        "why": "★区切りから決まるモードが1つでなくても書く"
               "（別のモードの枠から書き換えられる）★",
        "file": "scripts/align_strategy.py",
        "before": "        if len(keys) != 1:",
        "after": "        if not keys:",
        "run": ["scripts/align_strategy.py"],
    },
    {
        "why": "★小数も受け取る（350.5 を黙って 350G に切り捨てる）★",
        "file": "scripts/align_strategy.py",
        "before": "    return v if type(v) is int else None",
        "after": "    return v if isinstance(v, (int, float)) else None",
        "run": ["scripts/align_strategy.py"],
    },
    {
        "why": "★数字の境目を見ない（12345G の後ろ4桁に食いつく）★",
        "file": "scripts/align_strategy.py",
        "before": 'GNUM = re.compile(r"(?<!\\d)(\\d{1,4})(?!\\d)\\s*G")',
        "after": 'GNUM = re.compile(r"(\\d{1,4})\\s*G")',
        "run": ["scripts/align_strategy.py"],
    },
    {
        "why": "★G が付いていない数値まで書き換える（周期・スルー回数）★",
        "file": "scripts/align_strategy.py",
        "before": 'GNUM = re.compile(r"(?<!\\d)(\\d{1,4})(?!\\d)\\s*G")',
        "after": 'GNUM = re.compile(r"(?<!\\d)(\\d{1,4})(?!\\d)")',
        "run": ["scripts/align_strategy.py"],
    },
    # ─── 2026-08-31・目次表（台帳#523）────────────────────────────
    {
        "why": "★新台・preview でも道具が目次に並ぶことにする"
               "（隠れている箱への行が出て、押しても飛べない）★",
        "file": "scripts/audit_render.py",
        "before": '    hide_tools = cls == "LEGACY_PREVIEW" or (is_auto and not _tp14.synced(machine, detail))',
        "after": "    hide_tools = False",
        "run": ["scripts/audit_render.py"],
    },
    # ─── 2026-12-26・表示点検の見逃し（捕まえられていない例外） ───
    {
        "why": "★表示点検：捕まえられていない例外（途中で止まったプログラム）を聞かない★",
        "file": "scripts/audit_render.py",
        "before": '    page.on("pageerror", on_pageerror)\n',
        "after": "",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★表示点検：集めたエラーを報告に足さない★",
        "file": "scripts/audit_render.py",
        "before": "    return ngs + judge_page_errors(errors)\n",
        "after": "    return ngs\n",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★表示点検：前の機種の聞き手を外さない★",
        "file": "scripts/audit_render.py",
        "before": '        page.remove_listener("pageerror", on_pageerror)\n',
        "after": "",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★一覧とチェッカーの照合：回数ごとの表の、交換率ごとの線を見ない★",
        "file": "scripts/recheck.py",
        "before": "        shown_any |= {_al._base_value(row)} | {_al._rate_value(row, rk) for rk in rate_all if rk}\n",
        "after": "        shown_any |= {_al._base_value(row)}\n",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★一覧とチェッカーの照合：添え書きの天井が違う数でも黙って外す★",
        "file": "scripts/recheck.py",
        "before": '        return "" if int(m.group(1)) in ceilings else m.group(0)\n',
        "after": '        return ""\n',
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★一覧とチェッカーの照合：添え書きの天井を狙い目の数字として比べる★",
        "file": "scripts/recheck.py",
        "before": '        return "" if int(m.group(1)) in ceilings else m.group(0)\n',
        "after": "        return m.group(0)\n",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★目次の並びを見ない"
               "（節が落ちても、目次と本文が同じように壊れれば通る）★",
        "file": "scripts/audit_render.py",
        "before": "    if got != want:\n"
                  '        return [f"R14: 目次の中身が違います',
        "after": "    if False:\n"
                 '        return [f"R14: 目次の中身が違います',
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★飛び先が実在するかを見ない（押しても動かない行が出る）★",
        "file": "scripts/audit_render.py",
        "before": '        if not it.get("exists"):',
        "after": "        if False:",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★目次そのものが見えていなくても通す（opacity:0 等）★",
        "file": "scripts/audit_render.py",
        "before": '    if not toc.get("block_shown"):\n'
                  '        return [f"R14: 目次が読者に見えていません',
        "after": '    if False:\n'
                 '        return [f"R14: 目次が読者に見えていません',
        "run": ["scripts/audit_render.py"],
    },
    # ─── 2026-08-31・CI再現の道具が「嘘の赤」を出さないこと ──────
    {
        "why": "★python を動かしている行を読み飛ばす"
               "（その検査を飛ばしたまま『全部通りました』と言う）★",
        "file": "scripts/ci_repro.py",
        "before": "        if _RUNS_PY.search(head):",
        "after": "        if False:",
        "run": ["scripts/ci_repro.py"],
    },
    {
        "why": "★引用符を自分で切る（本物のワークフローの行で、"
               "引用符ごと引数に渡る＝すでにCIと違うものを動かす）★",
        "file": "scripts/ci_repro.py",
        "before": "        toks = shlex.split(raw, posix=True)",
        "after": "        toks = raw.split()",
        "run": ["scripts/ci_repro.py"],
    },
    {
        "why": "★再現できないシェルの書き方を、黙って切って通す"
               "（パイプ・入力のリダイレクト・複数コマンド）★",
        "file": "scripts/ci_repro.py",
        "before": "    return not r\n\n\ndef _parse",
        "after": "    return True\n\n\ndef _parse",
        "run": ["scripts/ci_repro.py"],
    },
    {
        "why": "★引数に混ざったシェルの記号を見ない"
               "（`python a.py|b` のように空白が無い形が素通りする）★",
        "file": "scripts/ci_repro.py",
        "before": "        if any(ch in a for ch in _META):",
        "after": "        if False:",
        "run": ["scripts/ci_repro.py"],
    },
    {
        "why": "★argv を作れない行を黙って通す（検査を飛ばしたのに緑になる）★",
        "file": "scripts/ci_repro.py",
        "before": '    if len(args) < 2 or args[0] != "python":',
        "after": "    if False:",
        "run": ["scripts/ci_repro.py"],
    },
    # ─── 2026-08-31・GitHubの検査を見る道具（番人が毎朝使う）──────
    {
        "why": "★自分の出力の文字の扱いを固定しない"
               "（Windowsの既定では合格の記号が書けず、"
               "緑でも赤でも毎回「見に行けなかった」になる）★",
        "file": "scripts/ci_status.py",
        "before": '        _s.reconfigure(encoding="utf-8", errors="replace")',
        "after": "        pass",
        "run": ["scripts/ci_status.py"],
    },
    {
        "why": "★utf-8 ではなく cp932 に固定する"
               "（例外は出ないが印が ? になる＝名前どおりの保証にならない）★",
        "file": "scripts/ci_status.py",
        "before": '        _s.reconfigure(encoding="utf-8", errors="replace")',
        "after": '        _s.reconfigure(encoding="cp932", errors="replace")',
        "run": ["scripts/ci_status.py"],
    },
    {
        "why": "★番人が毎朝呼ぶ点検が、自分の出力の文字の扱いを固定しない"
               "（他人の取り込みの副作用に寄りかかった状態へ戻る）★",
        "file": "scripts/add_machine_health.py",
        "before": '        _s.reconfigure(encoding="utf-8", errors="replace")',
        "after": "        pass",
        "run": ["scripts/add_machine_health.py"],
    },
    # ─── 2026-08-31・手作業のコミットの記録（台帳#527）──────────
    {
        "why": "★理由が無くても手作業のコミットを記録する"
               "（何のために通したのか、あとから誰にも分からなくなる）★",
        "file": "scripts/task_guard.py",
        "before": '    if len(str(why or "").strip()) < 10:',
        "after": "    if False:",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★手作業の記録を読まない"
               "（記録して通す道が塞がり、--no-verify に戻る）★",
        "file": "scripts/pre_push_check.py",
        "before": '    for r in (data.get("manual_commits") or []):',
        "after": "    for r in []:",
        "run": ["scripts/pre_push_check.py"],
    },
    # ─── 2026-08-31・base タグを構造で見る（実際に事故を起こした）──
    {
        "why": "★base タグを構造で見ない"
               "（コメントの中の文字列を実タグと誤認し、"
               "120ページから base が消える／2個でも通る）★",
        "file": "scripts/html_check.py",
        "before": '    if bases != ["/"]:',
        "after": "    if False:",
        "run": ["scripts/html_check.py"],
    },
    {
        "why": "★ふつうの表を公開データに残さない"
               "（許可値には通るのに、表が消えて節ごと落ちる）★",
        "file": "scripts/gates.py",
        "before": '        if new.get("type") == "table":',
        "after": "        if False:",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★ふつうの表のセルが文字かを見ない（辞書が公開データに入る）★",
        "file": "scripts/gates.py",
        "before": "        if not all(_is_str(c) for c in cells):",
        "after": "        if False:",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★新台経路の機種まで表へ移す"
               "（毎晩のタスクが作り直すので戻る／夜の公開を止めうる）★",
        "file": "scripts/tableize_spec.py",
        "before": "        if slug in auto:",
        "after": "        if False:",
        "run": ["scripts/tableize_spec.py"],
    },
    {
        "why": "★「出典が読めなかった」を「材料が無い」より後に見る"
               "（読めない晩まで黙って、29回失敗しても無音になる）★",
        "file": "scripts/add_machine_run.py",
        "before": '    ("材料のページを取れません", "SOURCE_FETCH_FAILED"),',
        "after": '    ("__使わない__", "SOURCE_FETCH_FAILED"),',
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★廃止した決まり文句を比べる単位に数える"
               "（その文を持つ既存記事が永久に育たなくなる・実害2機種）★",
        "file": "scripts/grow_machine.py",
        "before": "        if t in RETIRED_BOILERPLATE:",
        "after": "        if False:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★まだ作っている文を免除していないかを見ない"
               "（本物の情報が消えても気づかない）★",
        "file": "scripts/grow_machine.py",
        "before": "        if t in src:",
        "after": "        if False:",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★文を落とすとき、完全な一文かを見ない"
               "（文の途中で切って意味を壊す）★",
        "file": "scripts/decide_now.py",
        "before": "    if len(spans) != 1:",
        "after": "    if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★文を落としたあと、要素が空になっても通す★",
        "file": "scripts/decide_now.py",
        "before": "    if not out.strip():",
        "after": "    if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★文の範囲が、元の文字を丸ごと切り出せるかを見ない"
               "（1文字も変えていないことの証明にならない）★",
        "file": "scripts/style_check.py",
        "before": "            if t[start:i + 1].strip():",
        "after": "            if t[start:i + 1].strip() and False:",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★行を分けるとき、元のセルと一致するかを見ない"
               "（分けるついでに文字を書き換えられる）★",
        "file": "scripts/decide_now.py",
        "before": "        if joined != src:",
        "after": "        if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★分けたあとの列の数を見ない（表が崩れる）★",
        "file": "scripts/decide_now.py",
        "before": "        if not isinstance(r, (list, tuple)) or len(r) != ncol:",
        "after": "        if False:",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★行の場所の書き方を確かめない（別の場所を書き換えられる）★",
        "file": "scripts/decide_now.py",
        "before": "    m = _ROW_AT.match(str(where or \"\"))",
        "after": "    m = _ROW_AT.match(\"sections[0].tables[0].rows[0]\")",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★基本スペックの本文と表を、別のものとして数える"
               "（表へ移した瞬間に13機種が永久に育たなくなる）★",
        "file": "scripts/grow_machine.py",
        "before": "            _sr = spec_row(t) if title == SPEC_TITLE else None",
        "after": "            _sr = None",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★表の基本スペックだけ別の形で数える（同上・表側）★",
        "file": "scripts/grow_machine.py",
        "before": "                if title == SPEC_TITLE and len(cells) == 2 \\",
        "after": "                if False and len(cells) == 2 \\",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★再検査で、基本スペックの表を本文と同じに見ない"
               "（機種名や未確認セルまで『根拠がない』と誤検知する）★",
        "file": "scripts/recheck.py",
        "before": '        if title == "基本スペック":',
        "after": "        if False:",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★新台の基本スペックを表で作らない（要望どおりにならない）★",
        "file": "scripts/build_new_article.py",
        "before": '        "title": "基本スペック", "type": "table",',
        "after": '        "title": "基本スペック", "type": "settei",',
        "run": ["scripts/build_new_article.py"],
    },
    # ─── 2026-08-31・Codexの13回目で入れた守り ──────────────────
    {
        "why": "★書くのに、どこへ書くかを言わせない"
               "（--apply だけで60機種すべてが書き換わる）★",
        "file": "scripts/tableize_spec.py",
        "before": "    if apply and not slugs and not want_all:",
        "after": "    if False:",
        "run": ["scripts/tableize_spec.py"],
    },
    {
        "why": "★機種の書き方を見ない（置き場の外のファイルを書ける）★",
        "file": "scripts/tableize_spec.py",
        "before": "        if bad:\n            return f\"★機種の書き方が違います: {bad}★\"",
        "after": "        if False:\n            return f\"★機種の書き方が違います: {bad}★\"",
        "run": ["scripts/tableize_spec.py"],
    },
    {
        "why": "★前の失敗が残した退避を上書きする"
               "（戻すための控えを自分で壊す）★",
        "file": "scripts/tableize_spec.py",
        "before": "            if os.path.exists(bak):\n                raise RuntimeError(",
        "after": "            if False:\n                raise RuntimeError(",
        "run": ["scripts/tableize_spec.py"],
    },
    # ─── 2026-08-31・Codexの11〜12回目で入れた守り ──────────────
    {
        "why": "★書いたあと読み直して確かめない"
               "（書いた内容とファイルに残った内容は別物）★",
        "file": "scripts/tableize_spec.py",
        "before": "        bad = [slug for p, slug, after, tmp in staged if _load(p) != after]",
        "after": "        bad = []",
        "run": ["scripts/tableize_spec.py"],
    },
    {
        "why": "★失敗しても元に戻さない"
               "（置き換えた分だけが変わったまま残る）★",
        "file": "scripts/tableize_spec.py",
        "before": "                shutil.copy2(bak, p)",
        "after": "                pass",
        "run": ["scripts/tableize_spec.py"],
    },
    {
        "why": "★変換前の本文が空でも通す（空の表を作れる）★",
        "file": "scripts/tableize_spec.py",
        "before": """    if not isinstance(body, list) or not body:
        return "変換前の本文が、空でない配列ではありません\"""",
        "after": """    if False:
        return "変換前の本文が、空でない配列ではありません\"""",
        "run": ["scripts/tableize_spec.py"],
    },
    {
        "why": "★変換後の全体を期待値と比べない"
               "（対象の節の中は何をしても通る）★",
        "file": "scripts/tableize_spec.py",
        "before": "    if after != expected:",
        "after": "    if False:",
        "run": ["scripts/tableize_spec.py"],
    },
    {
        "why": "★旧基準値の重複を見ない"
               "（[A,B,B] と [A,B] が一致して乗り換えが通る）★",
        "file": "scripts/style_check.py",
        "before": "            if len(was) != len(items):",
        "after": "            if False:",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★乗り換えで、材料が基準値と同じかを見ない"
               "（丸ごと入れ替わっても通る）★",
        "file": "scripts/style_check.py",
        "before": "            if mine != was:",
        "after": "            if False:",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★木の比較で class を見ない"
               "（settei-table と data-table を取り違えても通る）★",
        "file": "scripts/audit_render.py",
        "before": '    if got.get("cls") != want.get("cls"):',
        "after": "    if False:",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★木の比較で文字を見ない"
               "（<th>A</th><td>B</td> と <th>AB</th><td></td> が同じになる）★",
        "file": "scripts/audit_render.py",
        "before": "        if got != want:",
        "after": "        if False:",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★木の比較で属性（href/colspan）を見ない★",
        "file": "scripts/audit_render.py",
        "before": '    if (got.get("at") or {}) != (want.get("at") or {}):',
        "after": "    if False:",
        "run": ["scripts/audit_render.py"],
    },
    # ─── 2026-08-31・文体の印（強調の記号を外す）────────────────
    {
        "why": "★印から強調の記号を外さない"
               "（<strong> を ** へ直すたびに違反が湧いて赤くなる）★",
        "file": "scripts/style_check.py",
        "before": '    t = _STRONG.sub("**", str(text or ""))',
        "after": '    t = str(text or "")',
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★印から文そのものを外す（どの文も同じ印＝違反の入れ替えが通る）★",
        "file": "scripts/style_check.py",
        "before": '    return _SPACES.sub(" ", t).strip()',
        "after": '    return ""',
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★乗り換えで、材料と基準値の件数が合うかを見ない★",
        "file": "scripts/style_check.py",
        "before": "            if len(items) != len(rows):",
        "after": "            if False:",
        "run": ["scripts/style_check.py"],
    },
    # ─── 2026-08-31・移す道具と、足りていなかった壊し方 ──────────
    {
        "why": "★gates が行の列数を見ない"
               "（見出しとずれた表が公開データに入る）★",
        "file": "scripts/gates.py",
        "before": "        if len(cells) != len(headers):",
        "after": "        if False:",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★新台の関所が表の行の列数を見ない"
               "（入口の層が抜ける・3層のうち1層）★",
        "file": "scripts/publish_new_machine.py",
        "before": "                bad_rows = [i for i, r in enumerate(tb[\"rows\"]) if len(r) != w]",
        "after": "                bad_rows = []",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★変換前の節の形（題と本文だけ）を確かめない★",
        "file": "scripts/tableize_spec.py",
        "before": "    if set(src.keys()) != _SECTION_KEYS_BEFORE:",
        "after": "    if False:",
        "run": ["scripts/tableize_spec.py"],
    },
    {
        "why": "★下見の中身を、変換前の本文と突き合わせない"
               "（下見を偽れば、偽の値を書ける）★",
        "file": "scripts/tableize_spec.py",
        "before": "    if again != [list(r) for r in rows_in]:",
        "after": "    if False:",
        "run": ["scripts/tableize_spec.py"],
    },
    {
        "why": "★太字でない行まで自動で移す"
               "（文章の途中の「：」で切って、文章を表にする）★",
        "file": "scripts/tableize_spec.py",
        "before": '_BOLD = re.compile(r"^\\*\\*(?P<label>[^*]+)\\*\\*：(?P<value>.*)$")',
        "after": '_BOLD = re.compile(r"^\\*?\\*?(?P<label>[^：]+)\\*?\\*?：(?P<value>.*)$")',
        "run": ["scripts/tableize_spec.py"],
    },
    {
        "why": "★本文に文字列でない要素があっても黙って進む（中身が消える）★",
        "file": "scripts/tableize_spec.py",
        "before": "    if not all(isinstance(x, str) for x in body):",
        "after": "    if False:",
        "run": ["scripts/tableize_spec.py"],
    },
    # ─── 2026-08-31・ふつうの表（要望③の土台）────────────────────
    {
        "why": "★ふつうの表の中身を見ない"
               "（セルの辞書・列数のずれが素通りし、読者が列を取り違える）★",
        "file": "scripts/audit_public.py",
        "before": '        if s.get("type") == "table":\n'
                  "            problems += _table_body_problems(slug, i, s)",
        "after": "        if False:\n            pass",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★表のセルが文字かを見ない（辞書がそのまま画面に出る）★",
        "file": "scripts/audit_public.py",
        "before": "            if not all(isinstance(c, str) for c in cells):",
        "after": "            if False:",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★列の数を見ない（見出しと行がずれた表を公開する）★",
        "file": "scripts/audit_public.py",
        "before": "            if len(cells) != len(heads):",
        "after": "            if False:",
        "run": ["scripts/audit_public.py"],
    },
    # ─── 2026-08-31・文体（です・ます）の検査 ────────────────────
    {
        "why": "★名簿に無い常体を見逃す形へ戻す"
               "（「…となる。」のような言い方が素通りする）★",
        "file": "scripts/style_check.py",
        "before": "    return bool(_OK_TAIL.search(t))",
        "after": "    return True",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★入れ替えを見つけない（古い違反を直して別に入れれば"
               "件数が同じまま通る＝走るたびに表記が変わる）★",
        "file": "scripts/style_check.py",
        "before": "    new = sorted(set(now) - want)",
        "after": "    new = []",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★同じ節に同じ文が2回あっても1つに畳む"
               "（2件目を足しても、片方を直しても集合が変わらない）★",
        "file": "scripts/style_check.py",
        "before": """                      # ★同じ文が同じ節に何度も出るときの通し番号★
                      str(row.get("nth") or 1)])""",
        "after": """                      # ★同じ文が同じ節に何度も出るときの通し番号★
                      ""])""",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★基準値が無いときに黙って作る"
               "（消してから実行すると、新しい違反を丸ごと取り込める）★",
        "file": "scripts/style_check.py",
        "before": "    if not os.path.isfile(path) and not init:",
        "after": "    if False:",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★base の置き場所を見ない"
               "（template の中や body の base を『入っている』と数え、"
               "実タグが入らなくなる）★",
        "file": "scripts/html_check.py",
        "before": '            if _names[-1:] == ["head"] and "template" not in _names:',
        "after": "            if True:",
        "run": ["scripts/html_check.py"],
    },
    {
        "why": "★gitが答えなかったことを『違う』に潰す"
               "（時間切れでも『祖先ではない』と読んで素通りする）★",
        "file": "scripts/task_guard.py",
        "before": "        return GIT_UNKNOWN, f\"{type(e).__name__}: {e}\"",
        "after": "        return 1, f\"{type(e).__name__}: {e}\"",
        "run": ["scripts/task_guard.py"],
    },
    {
        "why": "★lead と表の注記を見ない（読者に出る文章の一部が対象外）★",
        "file": "scripts/style_check.py",
        "before": '    _check_text(out, slug, "lead", detail.get("lead"))',
        "after": "    pass",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★括弧の中の「。」でも切る"
               "（文でない断片が『体言止め』に見え、数が水増しされる）★",
        "file": "scripts/style_check.py",
        "before": "        if ch == \"。\" and depth == 0:",
        "after": "        if ch == \"。\":",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★ラベルと値の行まで文体を求める"
               "（表へ移すべき行が毎日「直せ」と出続ける）★",
        "file": "scripts/style_check.py",
        "before": "    return 1 <= len(head) <= _LABEL_MAX",
        "after": "    return False",
        "run": ["scripts/style_check.py"],
    },
    # ─── 2026-09-17・台帳を人の手なしで閉じる（閉じる入口を1本にする）────
    {
        "why": "★控えを甘い読み方で読む"
               "（契約を満たさない記録・出典が1社だけの値でも、"
               "裏取り待ちの案件が閉じる）★",
        "file": "scripts/recheck.py",
        "before": "        got = _cv.load(require_exists=True)",
        "after": "        got = _cv.load(strict=False, require_exists=True)",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★控えが読めないときに合格にする（確かめていないのに閉じる）★",
        "file": "scripts/recheck.py",
        "before": "        return _result(ERROR, f\"確定値の控えを読めません: {e}\", args)",
        "after": "        return _result(PASS, f\"確定値の控えを読めません: {e}\", args)",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★見た中身の指紋を返さない（確かめてから閉じるまでに控えが差し替わっても気づけない）★",
        "file": "scripts/recheck.py",
        "before": "    _obs = {\"record_sha256\": _sha(json.dumps(rec, ensure_ascii=False,",
        "after": "    _obs = {\"record_sha256_\": _sha(json.dumps(rec, ensure_ascii=False,",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★判断者を大文字小文字のまま見る（同じ名前が別人に見える）★",
        "file": "scripts/confirmed_values.py",
        "before": "    return {str(x).strip().casefold() for x in (who or []) if str(x).strip()}",
        "after": "    return {str(x).strip() for x in (who or []) if str(x).strip()}",
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-09-18・ページの指紋（台帳#696） ─────────────────────
    {
        "why": "★ページの指紋を「読む文字」から全文へ戻す"
               "（なな徹のCSSのunix秒・DMMのcsrf-tokenだけで指紋が変わり、"
               "2AIが決めた控えが数秒で失効して新台が永久に作れない）★",
        "file": "scripts/fetched_page.py",
        "before": "        self.text_sha256 = _ua.readable_sha256(self.cleaned_html)",
        "after": ("        self.text_sha256 = hashlib.sha256("
                  + chr(10)
                  + "            self.cleaned_html.encode(\"utf-8\")).hexdigest()"),
        "run": ["scripts/fetched_page.py"],
        "issues": [696],
    },
    {
        "why": "★控えと突き合わせる側だけ全文の指紋に戻す"
               "（器の側と作り方が割れ、同じページなのに永久に一致しない）★",
        "file": "scripts/maker_identity_cache.py",
        "before": "    return _uas.readable_sha256(page.cleaned_html)",
        "after": ("    import hashlib as _hx" + chr(10)
                  + "    return _hx.sha256(str(getattr(page, \"cleaned_html\", \"\")"
                  + " or \"\").encode(\"utf-8\")).hexdigest()"),
        "run": ["scripts/maker_identity_cache.py"],
        "issues": [696],
    },
    {
        "why": "★許可証を受け取る側だけ全文の指紋に戻す"
               "（鍵を出す側と食い違い、材料を1つも読めなくなる）★",
        "file": "scripts/model_code_lookup.py",
        "before": "        _sha = _uag.readable_sha256(str(html or \"\"))",
        "after": ("        import hashlib as _hy" + chr(10)
                  + "        _sha = _hy.sha256(str(html or \"\")"
                  + ".encode(\"utf-8\")).hexdigest()"),
        "run": ["scripts/model_code_lookup.py"],
        "issues": [696],
    },
    {
        "why": "★逐語を探す形の空白詰めをやめる"
               "（2AIが行をまたいで引用すると照合できなくなる）★",
        "file": "scripts/user_area.py",
        "before": "    return \" \".join(readable_text(cleaned_html).split())",
        "after": "    return readable_text(cleaned_html)",
        "run": ["scripts/fetched_page.py"],
        "issues": [696],
    },
    {
        "why": "★指紋を数える形で、行の境目まで潰す"
               "（★2AIが読む形が違うのに指紋が同じになる★＝"
               "「天井G数／改行／1200G」と「天井G数 1200G」を区別できない。"
               "＝読むものが変わっても控えが効き続ける）★",
        "file": "scripts/user_area.py",
        "before": ("    return \"\\n\".join(\" \".join(ln.split())" + chr(10)
                   + "                     for ln in readable_text(cleaned_html).splitlines()"
                   + chr(10) + "                     if ln.strip())"),
        "after": "    return \" \".join(readable_text(cleaned_html).split())",
        "run": ["scripts/fetched_page.py"],
        "issues": [696],
    },
    {
        "why": "★「使わない」の控えを生HTML全文の指紋で照合する"
               "（飾りが変わるだけで毎回失効し、同じページを毎晩聞き直して"
               "3回の枠を食いつぶす）★",
        "file": "scripts/page_reading.py",
        "before": "        if _text_sha(raw) != str(rec.get(\"text_sha256\")):",
        "after": "        if _rf.sha256(raw) != str(rec.get(\"raw_sha256\")):",
        "run": ["scripts/page_reading.py"],
        "issues": [696],
    },
    {
        "why": "★構造だけ変わったときの読取器の検査を、呼ばずに素通りさせる"
               "（空の一覧を返す検査なので、呼び出しを外しても緑のまま＝罠㊸。"
               "呼び出しそのものを見る検査で止める）★",
        "file": "scripts/fetched_page.py",
        "before": "    _sp = structure_only_change_problems()",
        "after": "    _sp = []  # structure_only_change_problems は呼ばない",
        "run": ["scripts/fetched_page.py"],
        "issues": [696],
    },
    {
        "why": "★「構造だけ変える」を何も変えないものにする"
               "（崩していない材料どうしを比べて、検査が飾りになる）★",
        "file": "scripts/fetched_page.py",
        "before": "    return h.replace(\"</th>\", \"</div>\").replace(\"</td>\", \"</div>\")",
        "after": "    return html",
        "run": ["scripts/fetched_page.py"],
        "issues": [696],
    },
    # ─── 2026-09-18・ポチポチくんの数値を2AIへ渡す（台帳#698） ────
    {
        "why": "★ポチポチくんが使う確率を2AIへ渡さない"
               "（読者が実際に設定推測に使う値なのに、2AIは記事だけを見て"
               "「どの出典にも無いので決められない」と結論し、台帳へ落ちる）★",
        "file": "scripts/decide_now.py",
        "before": "            out[\"counter\"] = _ct",
        "after": "            out[\"counter\"] = {}",
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    {
        "why": "★名簿（MACHINE_CONFIGS）の中だけを読むのをやめ、"
               "ファイル全体から同名の区画を探す"
               "（別のJSにある同じ名前の数値が、この機種の材料として2AIに渡る）★",
        "file": "scripts/decide_now.py",
        "before": ("    got = {k: dict(v) for k, v in" + chr(10)
                   + "           (_esr.extract_rates(src).get(slug) or {}).items()}"),
        "after": ("    _mv = re.search(r\"(?m)^\\s*\" + re.escape(slug)"
                  + " + r\"\\s*:\\s*\\{\", src)" + chr(10)
                  + "    _blk = src[_mv.end():_mv.end() + 4000] if _mv else \"\""
                  + chr(10)
                  + "    got = {}" + chr(10)
                  + "    for _f, _i in re.findall("
                  + "r\"([a-zA-Z_]+):\\s*\\{([^{}]*)\\}\", _blk):" + chr(10)
                  + "        _v = {s_: \"1/\" + x_ for s_, x_ in"
                  + " re.findall(r\"(\\d+)\\s*:\\s*1/([\\d.]+)\", _i)}" + chr(10)
                  + "        if _v:" + chr(10)
                  + "            got.setdefault(_f, _v)"),
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    {
        "why": "★表のセルを直せなくする"
               "（表へ移した事実は更新タスクから一切直せなくなる＝"
               "実測86記事・1,724セルが読者に誤った値を出したまま止まる）★",
        "file": "scripts/decide_now.py",
        "before": "    ct = cell_target(where)\n    if not ct:\n        return None",
        "after": "    ct = cell_target(where)\n    if True:\n        return None",
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    {
        "why": "★指した節と違う節のセルも書き換える"
               "（同じ位置にある別の節の値を、黙って壊す）★",
        "file": "scripts/decide_now.py",
        "before": "    if si != want_si:\n        return None",
        "after": "    if False:\n        return None",
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    {
        "why": "★「そもそも無い」と「区画は在るのに読めない」を混ぜる"
               "（ポチポチくんの書き方が変わって読めなくなっても、"
               "静かに『渡していない状態』へ戻り、誰も気づかない）★",
        "file": "scripts/decide_now.py",
        "before": "        return {\"_unreadable\": slug} if block else {}",
        "after": "        return {}",
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    {
        # ★★「知らない種類は例外で止める」行そのものは登録しない★★
        #   （2026-09-18）＝いま全部の種類が処理されているので**発火しない**＝
        #   どの試験も捕まえられない（罠㊻＝捕まらない壊し方は証拠にならない）。
        #   あれは「あとで種類を足した人」への runtime の受け皿として残す。
        #   ★代わりに、書き込み側から種類を落とす★＝
        #   組めるのに書かれない、が本当に赤くなることを見る。
        "why": "★組んだ書き換えを、書き込み側で処理しない"
               "（★組んだのに書いていないのに「書きました N 件」と報告する★）★",
        "file": "scripts/decide_now.py",
        "before": ("            elif kind in (\"table_cell\", \"table_cell_in\"):"
                   + chr(10) + "                # ★表のセル★"
                   + "（2026-09-18・台帳#698）"),
        "after": ("            elif False:" + chr(10)
                  + "                # ★表のセル★（2026-09-18・台帳#698）"),
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    # ★★「書く直前のセルの照合」は登録しない★★（2026-09-18）＝
    #   行や中身がずれる経路（同じ表を2回分ける／同じ表で分けてセルを直す／
    #   同じセルを2回直す）を**全部、計画の段階で断る**ようにしたので、
    #   あの照合はもう発火しない＝壊しても試験は赤くならない（罠㊻）。
    #   ★2026-09-18に一度「もう発火しない」と書いたが、そのときは誤りだった★＝
    #   同じセルを2回直す経路が残っていた（Codexの6回目で指摘・実際に到達した）。
    #   ★いまは断る側を全部登録してある★（下の3件）。照合は純粋な保険。
    {
        "why": "★セルの座標を「場所の特定」から外す"
               "（★セルの一部だけを直すとき、文のまとまりまで広げて確かめる"
               "検査が候補0件で素通りする★）★",
        "file": "scripts/decide_now.py",
        "before": "    _cc = cell_target(w)\n    if _cc:",
        "after": "    _cc = cell_target(w)\n    if False:",
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    {
        "why": "★行を分ける操作と、同じ表のセル直しの同時実行を断らない"
               "（★ずれた先がたまたま同じ文字なら書く直前の照合も通り、"
               "挿入された別のセルを書き換える★）★",
        "file": "scripts/decide_now.py",
        "before": "            if _at:",
        "after": "            if False:",
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    {
        "why": "★同じ表を2回分けるのを断らない"
               "（★1回目で行がずれ、ずれた先が同じ文字なら"
               "挿入された行のほうを分けてしまう＝本来の行は残る★）★",
        "file": "scripts/decide_now.py",
        "before": "        if len(_ris) > 1:",
        "after": "        if False:",
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    {
        "why": "★同じ場所を2回直すのを断らない"
               "（★計画はどれも変更前の記事から組まれるので全部通り、"
               "本文なら黙って後のものだけが効き、セルなら書く時だけ失敗する★）★",
        "file": "scripts/decide_now.py",
        "before": "        if len(_as) > 1:",
        "after": "        if False:",
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    {
        # ★説明は「実際に漏れるもの」だけを書く★（2026-09-18・Codexの8回目）
        #   ★鍵を種類へ戻しても `drop_line × drop_line` は捕まる★
        #   （同じ種類・同じ位置なので）。漏れるのは**交差**だけ。
        "why": "★本文を「種類」でまとめる（物理の場所でまとめない）"
               "（★直す × 消す の交差が同じ鍵に入らず、"
               "同じ行に両方並べても気づけない★）★",
        "file": "scripts/decide_now.py",
        "before": ('        _key = (("body", _si, _bi) if _fam in ("replace", "drop")'
                   + chr(10) + '                else (_fam, _si, str(_bi)))'),
        "after": "        _key = (_fam, _si, str(_bi))",
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    {
        "why": "★消す操作を「同じ場所」の検査から外す"
               "（★同じ行を2回消す決定が、計画に2件入るのに削除は集合に畳まれて"
               "1件になり、「2件やりました」と報告して1件しか効かない★）★",
        "file": "scripts/decide_now.py",
        "before": '        if _k == "split_row":\n            continue',
        "after": '        if _k in ("split_row", "drop"):\n            continue',
        "run": ["scripts/decide_now.py"],
        "issues": [698],
    },
    # ★★`except` の型を広げる壊し方は登録しない★★（2026-09-18）＝
    #   `try` の範囲を「写しの上の書き換え」だけに狭めたので、
    #   ファイルへ書く所は**もう try の外**にある。
    #   ＝型を広げても観測できる違いが出ない（＝どの試験も捕まえられない）。
    #   ★守っているのは範囲のほう★で、型は取り違え防止の名札。
    # ─── 2026-09-24・更新タスクの自己修正 ───
    {
        "why": "★1社だけで採った機械の値が、2社で確定した値を押しのける"
               "（★タコスロの機械割がDMM単独の98.7〜108.5%になり、"
               "2AIが技術介入の列を除いて決めた98.7〜106.2%が消える★）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if field in adopted and not _weaker:",
        "after": "            if field in adopted:",
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-09-25・更新タスクの自己修正（checker_verdict の書式）───
    {
        "why": "★狙い目の線を書くとき machines.json を字下げ2で書き直す"
               "（★線を1本入れただけで全行が変わる差分になり、本当の変更が埋もれる★）★",
        "file": "scripts/checker_verdict.py",
        "before": "newline=\"\\n\") as f:\n        f.write(json.dumps(ms, ensure_ascii=False, indent=1) + \"\\n\")",
        "after": "newline=\"\\n\") as f:\n        f.write(json.dumps(ms, ensure_ascii=False, indent=2) + \"\\n\")",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★狙い目の線を書くとき machines.json を Windows の改行（CRLF）で書く"
               "（★全行が変わる差分になる★）★",
        "file": "scripts/checker_verdict.py",
        "before": "    with open(tmp, \"w\", encoding=\"utf-8\", newline=\"\\n\") as f:\n        f.write(json.dumps(ms,",
        "after": "    with open(tmp, \"w\", encoding=\"utf-8\", newline=\"\\r\\n\") as f:\n        f.write(json.dumps(ms,",
        "run": ["scripts/checker_verdict.py"],
    },
    # ─── 2026-09-25・更新タスクの自己修正 ───
    {
        "why": "★天井の箱で、1社だけの機械の行が2社で確定した同じ天井と並んで残る"
               "（★同じ CZ間600G が2行になり、見出しの区別 AT間／CZ間 が外れて"
               "リコリス・リコイルの育成が毎朝止まる★）★",
        "file": "scripts/confirmed_values.py",
        "before": "                        return isinstance(r, dict) and _same_ceiling_box(r, _v)",
        "after": "                        return isinstance(r, dict) and _core(r) == _core(_v)",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★箱の行を比べるとき、全角・空白・型をそろえない"
               "（★控えの「ＣＺ間」「Ｇ」が機械の「CZ間」「G」と別物に見え、"
               "画面では同じ見出しの天井が2行並んで育成が止まる★）★",
        "file": "scripts/confirmed_values.py",
        "before": '    s = unicodedata.normalize("NFKC", str(x))\n    return " ".join(s.split())',
        "after": "    return str(x)",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★同じ事実の行が既にあっても控えを足してしまう"
               "（★機械が2社で採った天井と控えが2行並ぶ／同じ材料へ2回足すと行が増える★）★",
        "file": "scripts/confirmed_values.py",
        "before": "                    if _strong_here or stamped.get(\"basis\") != \"INDEPENDENT_MULTI\":\n                        continue",
        "after": "                    if _strong_here or stamped.get(\"basis\") != \"INDEPENDENT_MULTI\":\n                        pass",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★注記（液晶G数など）を片方だけが書いている天井を別物とみなす"
               "（★同じ CZ間600G が注記の有無だけで2行並び、見出しが外れて育成が止まる★）★",
        "file": "scripts/confirmed_values.py",
        "before": "        if na and nb and na != nb:",
        "after": "        if na != nb:",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★箱の行を比べるとき、空の値（games_disputed=False など）も比べる"
               "（★CZの実物の行が控えと一致せず、同じCZが2行並ぶ★）★",
        "file": "scripts/confirmed_values.py",
        "before": "                    if nv:\n                        out[k] = nv",
        "after": "                    if True:\n                        out[k] = nv",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★天井が同じかを見るとき恩恵を比べない"
               "（★同じ600Gでも CZ当選 と AT当選 の天井を1行に潰し、別の事実が消える★）★",
        "file": "scripts/confirmed_values.py",
        "before": "    if _ceiling_benefit(a) != _ceiling_benefit(b):\n        return False",
        "after": "    if False:\n        return False",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★曖昧の判定で、空の値（注記なし）も違う値として数える"
               "（★注記なしと液晶G数の組を曖昧扱いし、同じ天井が3行に増える★）★",
        "file": "scripts/confirmed_values.py",
        "before": "                        if all(all(not x or _dc[k] == x for k, x in _det(h).items())",
        "after": "                        if all(all(_dc[k] == x for k, x in _det(h).items())",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★行の確からしさ（濃厚・確定）を LIKELY・GUARANTEED にそろえない"
               "（★同じ天井が表記の違いだけで2行になる★）★",
        "file": "scripts/confirmed_values.py",
        "before": "        cert = c2 if c2 != \"PLAIN\" else row_cert.upper()",
        "after": "        cert = row_cert",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★控えより詳しい条件（区間・注記）を持つ行があっても置き換える"
               "（★「CZ間」「液晶G数」の条件が記事から消える★）★",
        "file": "scripts/confirmed_values.py",
        "before": "                    if _richer:\n                        rows[:] = [r for r in rows",
        "after": "                    if False:\n                        rows[:] = [r for r in rows",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★同じ控えがもう入っていても足してしまう"
               "（★曖昧で寄せなかった天井が、呼ぶたびに1行ずつ増える★）★",
        "file": "scripts/confirmed_values.py",
        "before": "                     and r.get(\"_field\") == field for r in rows):",
        "after": "                     and r.get(\"_field\") == field and False for r in rows):",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★注記なしの控えが2つの別の天井に当たっても寄せてしまう"
               "（★液晶G数と内部G数の天井が1行に潰れる★）★",
        "file": "scripts/confirmed_values.py",
        "before": "                    if _cover is None:\n                        _hits = []",
        "after": "                    if _cover is None:\n                        pass",
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-09-26・更新タスクの自己修正（育成の sitemap）───
    {
        "why": "★検索に載っている機種を育てると、既にある sitemap の行で例外になる"
               "（★書き込みが全部取り消され、材料が増えても記事に入らない★）★",
        "file": "scripts/grow_machine.py",
        "before": "        if f\"{_pub.SITE_ORIGIN}/machines/{slug}/\" in _pub._sitemap_locs(sm):\n            return sm, False\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★載せたまま育てたとき、sitemap が変わっていないことを確かめない"
               "（★行が消えたり増えたりしても書き込みが通る★）★",
        "file": "scripts/grow_machine.py",
        "before": "                after += _pub.check_sitemap_kept(sm.replace(\"\\r\\n\", \"\\n\"))\n",
        "after": "                pass\n",
        "run": ["scripts/grow_machine.py"],
    },
    # ─── 2026-09-27・更新タスクの自己修正（CZ注記の単独確認の断り）───
    # ─── 2026-10-01・更新タスクの自己修正（育成に新台の範囲を当てない）───
    {
        "why": "★育成が本人性の確認に新台の範囲（導入月）を当てる"
               "（★導入2か月目の公開済み機種が毎朝『新台の範囲外』で止まり、何も育たない★）★",
        "file": "scripts/grow_machine.py",
        "before": "    vo = verify(name, url, maker, _chk_release, require_recent=False)\n",
        "after": "    vo = verify(name, url, maker, _chk_release)\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★DMMの本人性確認が require_recent を無視して常に新台の範囲を見る"
               "（★呼ぶ側が外しても、育成が導入2か月目から止まる★）★",
        "file": "scripts/add_machine_run.py",
        "before": "    if require_recent and out[\"release\"] \\\n",
        "after": "    if out[\"release\"] \\\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★入口（verify_official）が require_recent をDMMの確認へ渡さない"
               "（★育成が外したつもりでも、下で新台の範囲が当たる★）★",
        "file": "scripts/add_machine_run.py",
        "before": ("                           release_is_cache=release_is_cache,\n"
                   "                           require_recent=require_recent)\n"),
        "after": "                           release_is_cache=release_is_cache)\n",
        "run": ["scripts/add_machine_run.py"],
    },
    # ─── 2026-10-02・導入日から数える打ち切り／未定／3日前の🔴 ──────────
    {
        "why": "★導入日からの日数を見ずに打ち切る"
               "（★8月に見つけた11月導入の機種が、導入前に待ち行列から消える★）★",
        "file": "scripts/pending_machines.py",
        "before": "        if gone < GIVE_UP_DAYS:\n",
        "after": "        if False:\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★DMMの「未定」を、読めない失敗と同じ型で返す"
               "（★番兵が未定の機種を毎朝『作れていない』と知らせる★）★",
        "file": "scripts/dmm_machine.py",
        "before": '            if "未定" in rel_raw:\n',
        "after": "            if False:\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★DMMの機種ページが取れなかったとき、HTTPの状態番号を持ち回らない（404で古い控えを外せない）★",
        "file": "scripts/dmm_machine.py",
        "before": '                           observations={"http_status": getattr(e, "status", None)})\n',
        "after": "                           observations={})\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★待ち行列：DMMの機種ページが404でも、その晩を数えない★",
        "file": "scripts/add_machine_run.py",
        "before": '        if (getattr(e, "observations", None) or {}).get("http_status") == 404:\n',
        "after": "        if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★待ち行列：機種ページがまた読めても、404の数をやめない★",
        "file": "scripts/add_machine_run.py",
        "before": "        _pend.clear_page_gone(work)       # ★ページは在る★\n",
        "after": "        pass\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★待ち行列：夜の処理が、今晩ページの無い行も記事づくりへ進める（毎晩5分ずつ空回りする）★",
        "file": "scripts/add_machine_run.py",
        "before": "        if _pend.page_gone_tonight(work):\n",
        "after": "        if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★待ち行列：夜の処理が、同じ機種かもしれない行・消えた行を2AIに聞かない★",
        "file": "scripts/add_machine_run.py",
        "before": "    pending_questions(pend)\n    if d[\"problems\"]:\n",
        "after": "    if d[\"problems\"]:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★待ち行列：2AIが別の機種と決めた組を、毎晩また聞く★",
        "file": "scripts/pending_machines.py",
        "before": "                if judged_different(a, b):     # ★両方の行に同じ記録を書くので片側で見る★\n",
        "after": "                if False:\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：別の機種と決めたあとでページが変わっても、もう聞かない★",
        "file": "scripts/pending_machines.py",
        "before": "            and rec.get(\"self_url\") == str(a.get(\"identity_url\") or \"\")\n",
        "after": "",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：前の晩までの404だけで「消えたか」を聞く（今晩は在るページまで）★",
        "file": "scripts/pending_machines.py",
        "before": "        if q in asked or not page_gone_tonight(it, night):\n",
        "after": "        if q in asked:\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：一度でも404だった行を、今晩もページが無いと読む★",
        "file": "scripts/pending_machines.py",
        "before": "    return str((it.get(\"page_gone\") or {}).get(\"last\") or \"\") == (night or _night())[:10]\n",
        "after": "    return bool(it.get(\"page_gone\"))\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：2行をまとめるとき、消す行にしかない日まで分かった導入日を捨てる★",
        "file": "scripts/pending_machines.py",
        "before": "        k[\"release_day\"] = d[\"release_day\"]\n",
        "after": "        pass\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：2行をまとめるとき、消した行の中身（古いページ・判断者）を残さない★",
        "file": "scripts/pending_machines.py",
        "before": "    k.setdefault(\"merged_from\", []).append({\n",
        "after": "    {}.setdefault(\"merged_from\", []).append({\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：新しいページへ移しても、ページが無い印を残す（翌晩また2AIに聞く）★",
        "file": "scripts/pending_machines.py",
        "before": "    it[\"state\"] = READY\n    clear_page_gone(it)\n",
        "after": "    it[\"state\"] = READY\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：試し直しで戻した行に古い404の印を残す（戻した晩に2AIへ誤った問いが出る）★",
        "file": "scripts/pending_machines.py",
        "before": "                if k not in (\"gave_up_at\", \"gone_reason\", \"gone_by\", \"gone_why\", \"page_gone\")}",
        "after": "                if k not in (\"gave_up_at\", \"gone_reason\", \"gone_by\", \"gone_why\")}",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：2AIがまとめた・移した古い番号がカレンダーに残ると、また新しい行として入れる（毎晩同じ問いが出る・Codex review304）★",
        "file": "scripts/pending_machines.py",
        "before": "        if folded is not None:\n",
        "after": "        if False:\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：まとめた先を消えた機種として外すと、古い番号をまた新しい行として入れる（Codex review305）★",
        "file": "scripts/pending_machines.py",
        "before": '    for it in list((data.get("items") or {}).values()) + list((data.get("gave_up") or {}).values()):\n',
        "after": '    for it in list((data.get("items") or {}).values()):\n',
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：試し直しで控えの行を捨てるとき、古い番号の履歴も捨てる（また入れ直される・Codex review306）★",
        "file": "scripts/pending_machines.py",
        "before": "                    _same.setdefault(_k, []).extend(json.loads(json.dumps(it[_k], ensure_ascii=False)))\n",
        "after": "                    pass\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：2行をまとめるとき、消す行の中身（型式名・食い違いの記録・前の履歴）を捨てる（Codex review304）★",
        "file": "scripts/pending_machines.py",
        "before": '"row": json.loads(json.dumps(d, ensure_ascii=False))})\n',
        "after": '"row": {}})\n',
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：まとめて消した行が前にまとめていた古い番号を、まとめた先からたどらない★",
        "file": "scripts/pending_machines.py",
        "before": '            stack.append(ent.get("row"))\n',
        "after": "            pass\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：新しいページへ移しても、古い番号のカレンダーで見た日付を行に残す（Codex review304）★",
        "file": "scripts/pending_machines.py",
        "before": '        "calendar_day": it.pop("calendar_day", ""), "calendar_seen": it.pop("calendar_seen", ""),\n',
        "after": '        "calendar_day": it.get("calendar_day", ""), "calendar_seen": it.get("calendar_seen", ""),\n',
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列の2AIの答え：判断者の組が無くても書く★",
        "file": "scripts/pending_same.py",
        "before": "    if not _cv.judges_exact(dec.get(\"by\")):\n",
        "after": "    if False:\n",
        "run": ["scripts/pending_same.py"],
    },
    {
        "why": "★待ち行列の2AIの答え：今晩ページが無かった行を残し、ページの在る行を消す★",
        "file": "scripts/pending_same.py",
        "before": "        elif k and d and _pend.page_gone_tonight(k) and not _pend.page_gone_tonight(d):\n",
        "after": "        elif False:\n",
        "run": ["scripts/pending_same.py"],
    },
    {
        "why": "★待ち行列の2AIの答え：ページが無かった印のない（生きている）機種まで外す・移す★",
        "file": "scripts/pending_same.py",
        "before": "        if it is not None and not it.get(\"page_gone\"):\n",
        "after": "        if False:\n",
        "run": ["scripts/pending_same.py"],
    },
    {
        "why": "★待ち行列の2AIの答え：もう別の行にあるページへ移して、同じ機種を2行にする★",
        "file": "scripts/pending_same.py",
        "before": "                    if (isinstance(other, dict) and other is not it\n",
        "after": "                    if (False and other is not it\n",
        "run": ["scripts/pending_same.py"],
    },
    {
        "why": "★待ち行列の2AIの答え：ログに残せなくても外す（どこにも記録が無い機種になる）★",
        "file": "scripts/pending_same.py",
        "before": "        if not _amr()._record_issue(\"site\", \"structural\", \"MATERIAL\", \"PENDING_PAGE_GONE\",\n",
        "after": "        if False and not _amr()._record_issue(\"site\", \"structural\", \"MATERIAL\", \"PENDING_PAGE_GONE\",\n",
        "run": ["scripts/pending_same.py"],
    },
    {
        "why": "★待ち行列：間の空いた404も続けてと数える（503の晩をはさんでも外れる）★",
        "file": "scripts/pending_machines.py",
        "before": "        cont = bool(g.get(\"last\")) and (date.fromisoformat(night) - date.fromisoformat(str(g[\"last\"])[:10])).days == 1\n",
        "after": "        cont = bool(g.get(\"last\"))\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：導入日が分からないまま外した控えを、二度と試し直さない★",
        "file": "scripts/pending_machines.py",
        "before": "        if age is None and it.get(\"gone_reason\"):\n            age = since\n",
        "after": "        if False:\n            age = since\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：同じ日の404を何回も数える（1晩で外れる）★",
        "file": "scripts/pending_machines.py",
        "before": '    if g.get("last") == night:\n        return\n',
        "after": '    if False:\n        return\n',
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：ページが消えた控えを、外した機種の控えへ移さずに捨てる★",
        "file": "scripts/pending_machines.py",
        "before": '    data.setdefault("gave_up", {})[str(queue_id)] = dict(it, gave_up_at=today, gone_reason="DMM_PAGE_GONE",\n'
                  '                                                         gone_by=list(by or []), gone_why=str(why or ""))\n',
        "after": "    pass\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★DMMの種別の札「（スマスロ）」を機種名として読み、自分のページを後継機の疑いで外す"
               "（モグモグ風林火山・見える子ちゃんの材料が消えた）★",
        "file": "scripts/dmm_machine.py",
        "before": "    ok2, why2 = _ci.check_tags(name_part, tags, [core])\n",
        "after": "    ok2, why2 = _ci.check_tags(head, tags, [core])\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★DMMの見出しの種別の括弧より後ろの宣伝語まで機種名として読む"
               "（★「ボーナストリガー」が加わった日からタコスロの育成が毎朝止まる★）★",
        "file": "scripts/dmm_machine.py",
        "before": "        name_part = head[:kinds[0].start()].strip()\n",
        "after": "        name_part = head\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★題の括弧の「本人の略称＋新台パチスロ」（（モンハン新台パチスロ））を本人の略称として読まない"
               "（★モンハン サンブレイクの控えが確かめ直しで全部 TAIL_CONFLICT になり育成が止まる★）★",
        "file": "scripts/model_code_lookup.py",
        "before": '        if _k >= 2 and _decor_compound(_wn[_k:]):\n',
        "after": "        if False:\n",
        "run": ["scripts/model_code_lookup.py"],
    },
    {
        "why": "★DMMの見出しの種別の括弧の頭に通称が付く形（（モンハン新台パチスロ））を括弧と読まない"
               "（★モンハン サンブレイクの育成が毎朝『続編・派生の語』で止まる★）★",
        "file": "scripts/dmm_machine.py",
        "before": '    r"\\s*[（(](?:[^（）()\\s]{1,20}?新台|新台)?(?:スマスロ|パチスロ|パチンコ|スマパチ)[）)]")\n',
        "after": '    r"\\s*[（(](?:新台)?(?:スマスロ|パチスロ|パチンコ|スマパチ)[）)]")\n',
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★DMMの見出しの「新台」の無い通称つきの括弧（（モンハンパチスロ））を括弧と読まない"
               "（★モンハン サンブレイクの育成が毎朝『続編・派生の語』で止まる★）★",
        "file": "scripts/dmm_machine.py",
        "before": "        kinds = [k for k in _DMM_KIND_SUFFIX_NICK.finditer(head) if _nick_is_own(head, k)]\n",
        "after": "        kinds = []\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★「新台」の無い通称つきの括弧を、通称がその機種名の略称でなくても切る"
               "（★「獣王（王者の帰還パチスロ）」を獣王のページとして通す★）★",
        "file": "scripts/dmm_machine.py",
        "before": "    return all(ch in rest for ch in nick)\n",
        "after": "    return True\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★「新台」の無い通称つきの括弧を、後ろに続編名があっても切る"
               "（★「獣王（獣王パチスロ）王者の帰還」を獣王のページとして通す★）★",
        "file": "scripts/dmm_machine.py",
        "before": '    r"\\s*[（(][^（）()\\s]{1,20}?(?:スマスロ|パチスロ|パチンコ|スマパチ)[）)](?=\\s*(?:設定判別|$))")\n',
        "after": '    r"\\s*[（(][^（）()\\s]{1,20}?(?:スマスロ|パチスロ|パチンコ|スマパチ)[）)]")\n',
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★DMMの見出しの種別がパチンコでも、名前が同じなら同定する"
               "（★同名のパチンコ版のページを本機として扱う★）★",
        "file": "scripts/dmm_machine.py",
        "before": "    if any(p in k.group(0) for k in kinds for p in _DMM_PACHINKO_KINDS):\n",
        "after": "    if False:\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★DMMの見出しの「（新台スマパチ）」をパチンコ側として断らない"
               "（★スマパチのページを名前だけで本機として扱う★）★",
        "file": "scripts/dmm_machine.py",
        "before": '_DMM_PACHINKO_KINDS = ("パチンコ", "スマパチ")\n',
        "after": '_DMM_PACHINKO_KINDS = ("パチンコ",)\n',
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★DMMの見出しに種別の括弧が2つ以上あっても最初で切る"
               "（★後ろの続編名を見落として別機種を同定する★）★",
        "file": "scripts/dmm_machine.py",
        "before": "    if len(kinds) == 1:\n",
        "after": "    if kinds:\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★DMMで日まで分かった導入日を待ち行列に残さない"
               "（★10/19導入を10/1と読んで誤って知らせる★）★",
        "file": "scripts/add_machine_run.py",
        "before": '            work["release_day"] = got["release_date"][:10]\n',
        "after": "            pass\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★DMMが「未定」と書いていても待ち行列に印を付けない★",
        "file": "scripts/add_machine_run.py",
        "before": '    work["release_tbd"] = True\n    work.pop("release_day", None)         # ★未定になったら古い日は使わない★\n',
        "after": '    work.pop("release_day", None)         # ★未定になったら古い日は使わない★\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★導入日が未定の機種でも、番兵が知らせる"
               "（★毎朝おなじ機種が出て、本物の警告が埋もれる★）★",
        "file": "scripts/add_machine_health.py",
        "before": '        if _page_tbd:\n            # ★★ただし DMMのカレンダーが',
        "after": "        if False:\n            # ★★ただし DMMのカレンダーが",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★導入3日前の知らせを🔴にしない"
               "（★運営者の指示「黄色じゃないよ それは赤にして」に反する★）★",
        "file": "scripts/add_machine_health.py",
        "before": "    return 2 if any(str(x).startswith(RED) for x in ng) else 1\n",
        "after": "    return 1\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★番兵が日の欄を見ず、年月（その月の1日）で導入日を読む"
               "（★ウミンチュの誤った知らせが戻る★）★",
        "file": "scripts/add_machine_health.py",
        "before": "        if _rel_a and not far_from_release(_rel_a, today) and not it.get(\"revived_at\"):\n",
        "after": "        if _rel_a and not far_from_release(it.get(\"release\"), today) and not it.get(\"revived_at\"):\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★知らせ始めるのを導入7日前に戻す（★運営者の指示は3日前★）★",
        "file": "scripts/add_machine_health.py",
        "before": "                     days: int = OWNER_ALERT_DAYS) -> bool:\n",
        "after": "                     days: int = 7) -> bool:\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★導入3日前の🔴を、材料が無い理由で止まった機種だけにする"
               "（★取得の失敗などで止まった機種は導入日に記事が無くても🔴にならない★"
               "＝Codex review200）★",
        "file": "scripts/add_machine_health.py",
        "before": "        if _rel_a and not far_from_release(_rel_a, today) and not it.get(\"revived_at\"):\n",
        "after": "        if code in PRE_RELEASE_QUIET and _rel_a and not far_from_release(_rel_a, today) and not it.get(\"revived_at\"):\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★「未定」の印があっても古い日付で60日打ち切る（★機種が黙って消える★）★",
        "file": "scripts/pending_machines.py",
        "before": '    if item.get("release_tbd"):\n        return ""\n',
        "after": "",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★DMMの日付が日から月へ戻っても、古い日を残す（★誤った🔴・早すぎる打ち切り★）★",
        "file": "scripts/add_machine_run.py",
        "before": '        else:\n            # ★日から月へ戻ったら、古い日を捨てる★（Codex review200）\n            work.pop("release_day", None)\n',
        "after": "",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★未定の機種も記事づくりへ進む（★毎晩の取得と2AIを無駄に使い、後ろの機種が遅れる★）★",
        "file": "scripts/add_machine_run.py",
        "before": '        if work.get("release_tbd"):\n            _log(f"  導入日が未定なので今晩は進めません: "\n',
        "after": '        if False:\n            _log(f"  導入日が未定なので今晩は進めません: "\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★読めなかった晩の空の導入日で、覚えていた導入日を消す"
               "（★導入3日前の🔴が出なくなる・Codex review201★）★",
        "file": "scripts/pending_machines.py",
        "before": '        if str(release or "").strip():\n            it["release"] = release\n',
        "after": '        it["release"] = release\n        if True:\n',
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★読めなかった晩の空のメーカーで、覚えていたメーカーを消す★",
        "file": "scripts/pending_machines.py",
        "before": '        if str(maker or "").strip():\n            it["maker"] = maker\n',
        "after": '        it["maker"] = maker\n',
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★導入日を最近確かめていなくても打ち切る"
               "（★延期・未定になった機種が古い日付のまま消える・review201★）★",
        "file": "scripts/pending_machines.py",
        "before": '        if str(it.get("release_checked") or "")[:10] != today[:10]:\n',
        "after": "        if False:\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★取れた晩に、名前の照合より後で未定の印を外す"
               "（★名前が食い違った機種が古い未定の印で黙って待ち続ける★）★",
        "file": "scripts/add_machine_run.py",
        "before": '    work.pop("release_tbd", None)\n    work["release_checked"] = _pend._today()\n    # ★名前が今も',
        "after": '    work["release_checked"] = _pend._today()\n    # ★名前が今も',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★取れた晩に「導入日を確かめた日」を残さない（★打ち切りが永久に起きず、"
               "または古い日で判断する★）★",
        "file": "scripts/add_machine_run.py",
        "before": '    work["release_checked"] = _pend._today()\n',
        "after": "",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★巡回で導入日が来ても、未定の印を残す（★🔴が出ない・review202★）★",
        "file": "scripts/pending_machines.py",
        "before": '            it.pop("release_tbd", None)\n',
        "after": "",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★打ち切る候補を取り直さずに決める（★延期・未定になった機種が消える★）★",
        "file": "scripts/add_machine_run.py",
        "before": "                fill_missing(_cand)\n",
        "after": "                pass\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★その晩以外のログまで数える（★前の晩・次の晩の打ち切りを今朝のものとして知らせる★）★",
        "file": "scripts/add_machine_health.py",
        "before": '    _night = (text.split(START_MARK, 1)[1] if START_MARK in text else "") \\\n',
        "after": '    _night = text + "" \\\n',
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★やり直せない理由で外した新台を朝の点検に出さない（★人知れず消える★）★",
        "file": "scripts/add_machine_health.py",
        "before": '                                ("[PENDING_PERMANENT_BLOCK]",\n',
        "after": '                                ("[NEVER_MATCHES]",\n',
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★導入日が変わっても日の欄を古いまま残す（★🔴が遅れる・要らない🔴が出る・review203★）★",
        "file": "scripts/pending_machines.py",
        "before": '            if len(_r) >= 10:\n                it["release_day"] = _r[:10]\n',
        "after": "            if False:\n                pass\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★やり直せない理由で外した新台を🟡にする（★もう記事にならないのに赤で届かない★）★",
        "file": "scripts/add_machine_health.py",
        "before": '                                 "やり直しても記事にできない理由で、待ち行列から外した", RED)):\n',
        "after": '                                 "やり直しても記事にできない理由で、待ち行列から外した", "")):\n',
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★DMMのカレンダー待ちの機種は、導入3日前を過ぎても知らせない★",
        "file": "scripts/add_machine_health.py",
        "before": "        if rel and not far_from_release(rel, today):\n            ng.append(f",
        "after": "        if False:\n            ng.append(f",
        "run": ["scripts/add_machine_health.py"],
    },
    # ─── 2026-10-02・合図を打ち続ける見張り役（task_lock） ──────────
    {
        "why": "★見張り役が、本体が終わっても合図を打ち続ける（★落ちたタスクのロックが残り続ける★）★",
        "file": "scripts/task_lock.py",
        "before": "        if not alive(owner_pid, owner_created):\n",
        "after": "        if False:\n",
        "run": ["scripts/task_lock.py"],
    },
    {
        "why": "★見張り役が上限の時間で止まらない（★固まった本体が次のタスクを締め出す★）★",
        "file": "scripts/task_lock.py",
        "before": "        if clock() - t0 > max_sec:\n",
        "after": "        if clock() - t0 > max_sec * 1000000:\n",
        "run": ["scripts/task_lock.py"],
    },
    {
        "why": "★ロックを手放した・奪われたあとも見張り役が止まらない★",
        "file": "scripts/task_lock.py",
        "before": "        if rc != 0:\n            why = \"ロックが自分のものでなくなった（解放・奪取）\"\n",
        "after": "        if False:\n            why = \"ロックが自分のものでなくなった（解放・奪取）\"\n",
        "run": ["scripts/task_lock.py"],
    },
    {
        "why": "★試験用の一時ロックでも見張り役を起こす（★試験が裏に見張り役を残す★）★",
        "file": "scripts/task_lock.py",
        "before": "    if os.path.abspath(lock_path) != os.path.abspath(LOCK_PATH):\n        return \"not_real_lock\"\n",
        "after": "",
        "run": ["scripts/task_lock.py"],
    },
    {
        "why": "★アプリ本体を本体とみなす（★ずっと生きているので、落ちたタスクのロックが上限まで残る★）★",
        "file": "scripts/task_lock.py",
        "before": "                return pid\n            return None\n",
        "after": "                return pid\n            return pid\n",
        "run": ["scripts/task_lock.py"],
    },
    {
        "why": "★本体の作成時刻が読めなくても生きているとみなす（★番号の使い回しで無関係のプロセスを本体にする★）★",
        "file": "scripts/task_lock.py",
        "before": "    return now_created is not None and created is not None and now_created == created\n",
        "after": "    return now_created is not None and (created is None or now_created == created)\n",
        "run": ["scripts/task_lock.py"],
    },
    {
        "why": "★上限を見張り役が起きた時刻から数える（★起こし直すと上限が延びる★）★",
        "file": "scripts/task_lock.py",
        "before": "        t0 -= max(0.0, ((now or datetime.datetime.now()) - _st).total_seconds())\n",
        "after": "        pass\n",
        "run": ["scripts/task_lock.py"],
    },
    {
        "why": "★夜の新台タスクの見張り役が朝4:30で止まらない（★固まった晩に5:05の朝のタスクが入れない★）★",
        "file": "scripts/task_lock.py",
        "before": 'KEEP_UNTIL = {"add-machine": "04:30"}\n',
        "after": "KEEP_UNTIL = {}\n",
        "run": ["scripts/task_lock.py"],
    },
    # ─── 2026-10-02・試験が残した公開途中の目印を夜のタスクが掃除する ──────────
    {
        "why": "★試験が残した公開途中の目印（zzz_）を見分けない（★毎晩止まり新台が永久に公開されない★）★",
        "file": "scripts/add_machine_run.py",
        "before": "    return _pub.is_selftest_marker(left)\n",
        "after": "    return False\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★名前（zzz_）だけで試験の目印とみなす（★本物の公開途中を試験の残骸として消す★）★",
        "file": "scripts/publish_new_machine.py",
        "before": '            and mk.get("selftest") is True)\n',
        "after": "            )\n",
        "run": ["scripts/add_machine_run.py", "scripts/publish_new_machine.py"],
    },
    {
        "why": "★天井の欄を次の1行しか見ない（★見出しと値のあいだに1行ある表で天井が空欄のままになる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "        near += lines[i:i + 3]\n",
        "after": "        near += lines[i:i + 2]\n",
        "run": ["scripts/ceiling_lookup.py"],
    },
    # ─── 2026-10-02・育成で2AIが「落としてよい」と決めた内容を受け取る ──────────
    {
        "why": "★2AIが落としてよいと決めた内容でも、消えたら止める（★同じ問いが毎朝くり返され育成が進まない★）★",
        "file": "scripts/grow_machine.py",
        "before": "            if _ok.get(_unit_label(u), 0) > 0:\n",
        "after": "            if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★落としてよい控えを、記事が変わっても効かせる（★古い判断で別の内容が消える★）★",
        "file": "scripts/grow_machine.py",
        "before": '    if dec.get("old_sha256") != detail_sha(old_detail):\n',
        "after": "    if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★落としてよいという決定を、判断者がそろっていなくても受け取る（★1つのAIだけで記事の内容を消せる★）★",
        "file": "scripts/grow_machine.py",
        "before": '    if not _cv.judges_exact(dec.get("by")):\n',
        "after": "    if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★掃除で戻せないものが残っても目印を消す（★翌晩は掃除されず、別の関所で黙って止まり続ける★）★",
        "file": "scripts/publish_new_machine.py",
        "before": '    return not any("触りません" in str(x) for x in (found or []))\n',
        "after": "    return True\n",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★落としてよい控えを、読むときに検査しない（★控えを直接書けば2AIを通さずに内容を消せる★）★",
        "file": "scripts/grow_machine.py",
        "before": "    if accept_loss_problems(dict(rec, slug=slug), old_detail):\n",
        "after": "    if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★認めた件数を数えない（★同じ文が2つ消えるとき1件の承認で全部を免除する★）★",
        "file": "scripts/grow_machine.py",
        "before": "                _ok[_unit_label(u)] -= 1   # ★2AIが落としてよいと決めた内容★\n",
        "after": "                pass\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★本番でも試験用の名前（zzz_）で新台を作れる（★掃除が本物を試験の残骸として消しうる★）★",
        "file": "scripts/add_machine_run.py",
        "before": "            or os.environ.get(_pub.SELFTEST_MARK_ENV) == \"1\")\n",
        "after": "            or True)\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★照合の文字を空白でつなぐ（★区切りの位置が違う別の文を取り違え、承認していない内容を消せる★）★",
        "file": "scripts/grow_machine.py",
        "before": "    return json.dumps([str(x).replace(ANY, \"（未確定）\") for x in u], ensure_ascii=False)\n",
        "after": "    return \" \".join(str(x) for x in u).replace(ANY, \"（未確定）\")\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★git が読めないときに「記録されていない」と読む（★記録済みの本物の zzz_ を消しうる★）★",
        "file": "scripts/publish_new_machine.py",
        "before": "            if _ls.returncode != 0:\n",
        "after": "            if False:\n",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★試験が本物の置き場に書くpush待ちの目印に札を付けない（★強制終了で残ると本物扱いで二度と掃除されず、夜の公開が止まる★）★",
        "file": "scripts/publish_new_machine.py",
        "before": '{"slug": "zzz_test56", "stage": "WRITTEN", "sha": "", "selftest": True}))',
        "after": '{"slug": "zzz_test56", "stage": "WRITTEN", "sha": ""}))',
        "run": ["scripts/publish_new_machine.py"],
    },
    # ─── 2026-10-02・読者に影響しうる小さめの穴 ──────────
    {
        "why": "★名簿の内部ID（net・okk…）をメーカーの照合に使う（★関係ない文字の一部に当たってMATCHになり、2AIを通らずに材料になる★）★",
        "file": "scripts/model_code_lookup.py",
        "before": '            toks = [str(conf.get("name") or "")]\n',
        "after": '            toks = [str(conf.get("name") or ""), str(mid)]\n',
        "run": ["scripts/model_code_lookup.py"],
    },
    {
        "why": "★何を数えるかの文に生の文字を入れる（★空白だけの値で「（   を数えます）」と出る★）★",
        "file": "scripts/build_new_article.py",
        "before": "    n = _counted_norm(c)\n",
        "after": "    n = str(c.get(\"counted\") or \"\")\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★前に無かったページが出てきても、モード・ゾーンを聞き直さない（★古い判断が記事に残る★）★",
        "file": "scripts/page_corpus.py",
        "before": '        return "CHANGED", f"前に無かったページが出てきました（{g}）"\n',
        "after": "        continue\n",
        "run": ["scripts/page_corpus.py"],
    },
    {
        "why": "★前の記録に本体の指紋が無いのに「同じ」と答える（★見ていないのに前の判断を使う★）★",
        "file": "scripts/page_corpus.py",
        "before": "    if _fp(text_of(root)) != was_fp:\n",
        "after": "    if was_fp and _fp(text_of(root)) != was_fp:\n",
        "run": ["scripts/page_corpus.py"],
    },
    {
        "why": "★記事を直す2AIへ、チェッカーの線を渡さない（★記事とカウンターの食い違いに気づけない★）★",
        "file": "scripts/decide_now.py",
        "before": "            if k in conf:\n                row[k] = conf[k]\n",
        "after": "            if False:\n                row[k] = conf[k]\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★2AIへ渡す線から、読者に見える天井・目安・周期を落とす（★記事との食い違いに気づけない★）★",
        "file": "scripts/decide_now.py",
        "before": '_CHECKER_KEYS = ("good", "caution", "excellent", "ceiling", "limit", "target",\n',
        "after": '_CHECKER_KEYS = ("good", "caution", "excellent", "ceiling",\n',
        "run": ["scripts/decide_now.py"],
    },
    # ─── 2026-10-02・交換率ごとの線を受け取る（#428） ──────────
    {
        "why": "★交換率ごとの線の逆転を、書く前に止めない（★交換率が良いほど深く回す誤った案内が残る★）★",
        "file": "scripts/checker_verdict.py",
        "before": "    out += rate_view_problems(_after, touched)\n",
        "after": "",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★その機種に無い交換率の線を受け取る★",
        "file": "scripts/checker_verdict.py",
        "before": "        if rk not in rates:\n",
        "after": "        if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★交換率ごとの注記に、作った数字を書かせる（★出典のどこにも無い数字が読者に出る★）★",
        "file": "scripts/checker_verdict.py",
        "before": "                if made:\n                    ng.append(f\"{rt}: 注記に、",
        "after": "                if False:\n                    ng.append(f\"{rt}: 注記に、",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★交換率ごとの線で、浅い→深いの順を見ない（★様子見が狙い目より深い線が通る★）★",
        "file": "scripts/checker_verdict.py",
        "before": "            if any(lv_vals[j][1] > lv_vals[j + 1][1] for j in range(len(lv_vals) - 1)):\n",
        "after": "            if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★交換率の比べに、byRate に行が無い交換率（等価・直下の値）を入れない★",
        "file": "scripts/checker_verdict.py",
        "before": "        views = [(r, rate_view(conf, r)) for r in rates]\n",
        "after": "        views = [(r, rate_view(conf, r)) for r in rates if r in (conf.get('byRate') or {})]\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★交換率ごとの値が、その欄の天井を超えても受け取る★",
        "file": "scripts/checker_verdict.py",
        "before": "                if ce is not None and val > ce:\n",
        "after": "                if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★線を変えて注記が古い数字のまま残るのを止めない（交換率ごと）★",
        "file": "scripts/checker_verdict.py",
        "before": "    out += new_note_problems(m, _after, touched)\n",
        "after": "",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★回数の表（周期・スルー）の欄にも byRate を書かせる（画面は読まない）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if _mode.get(\"hasCycle\") or _mode.get(\"hasSuru\") or any(\n",
        "after": "    if False and any(\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★新しい欄を byRate だけで作らせる（ほかの交換率に線が無くなる）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if \"good\" not in vals and not ((md.get(\"byRate\") or \"rows\" in md) and key in _have):\n",
        "after": "        if \"good\" not in vals and not (md.get(\"byRate\") or \"rows\" in md):\n",
        "run": ["scripts/checker_verdict.py"],
    },
    # ─── 2026-10-04・番兵が導入前に黙るのは「名鑑ページの採否を2AIに聞いている」だけ ───
    {
        "why": "★導入前のメーカー照合待ち（名鑑ページの採否を2AIに聞いている）で毎朝🟡を出す（意図して待っている機種で本物の警告が埋もれる）★",
        "file": "scripts/add_machine_health.py",
        "before": "                     \"MAKER_REVIEW_PENDING\",\n",
        "after": "\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★メーカーの本物の異常（食い違い）まで『2AIに聞いている』として番兵が黙る★",
        "file": "scripts/add_machine_run.py",
        "before": "    (\"メーカーが食い違います\", \"MAKER_UNRESOLVED\"),\n",
        "after": "",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★線がすでに同じだと一覧の作り直しを流さない（途中で失敗した状態が二度と収束しない・Codex review219）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if rate_keys(new) and not dry_run:\n            return _rebuild_target_text()\n",
        "after": "",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★新台ページの期待値早見表に、狙い目から作る列が出ていても止めない（記事の『未確認』と食い違う）★",
        "file": "scripts/audit_render.py",
        "before": "        bad = [h for h in (v.get(\"heads\") or []) if any(w in str(h) for w in EV_TARGET_HEADS)]\n",
        "after": "        bad = []\n",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★新台ページの帯の表で、判定の印の付いた行が出ていても止めない（見出し『判定』は名簿で拾えない形がある）★",
        "file": "scripts/audit_render.py",
        "before": "        if bad or int(v.get(\"judged\") or 0) > 0 or \"狙い目比\" in str(v.get(\"notes\") or \"\"):\n",
        "after": "        if bad or \"狙い目比\" in str(v.get(\"notes\") or \"\"):\n",
        "run": ["scripts/audit_render.py"],
    },
    # ─── 2026-10-04・新台の狙い目を4か所で同じ線から出す（target_projection） ───
    {
        "why": "★新台の狙い目：線が一部の状態にしか無くても『そろっている』とする（線の無い欄で undefined が出る）★",
        "file": "scripts/target_projection.py",
        "before": "    if not all(_good_ok(s[\"good\"]) for s in st):\n",
        "after": "    if not any(_good_ok(s[\"good\"]) for s in st):\n",
        "run": ["scripts/target_projection.py"],
    },
    {
        "why": "★新台の狙い目：2AIが決めた0Gの線を『使えない線』と読み、狙い目を4か所とも隠す（2026-11-08・Codexの指摘）★",
        "file": "scripts/target_projection.py",
        "before": "    return type(v) is int and 0 <= v < NO_TARGET\n",
        "after": "    return type(v) is int and 0 < v < NO_TARGET\n",
        "run": ["scripts/target_projection.py"],
    },
    {
        "why": "★新台の狙い目：機種行の指紋がいまの線と合わなくても関所が止めない（古い記事と新しい線が並ぶ）★",
        "file": "scripts/target_projection.py",
        "before": "    if mid and mid != want:\n",
        "after": "    if False:\n",
        "run": ["scripts/target_projection.py"],
    },
    {
        "why": "★新台の狙い目：記事の狙い目の文を手で変えても関所が止めない★",
        "file": "scripts/target_projection.py",
        "before": "        if len(secs) != 1 or secs[0].get(\"body\") != [article_text(m)]:\n",
        "after": "        if False:\n",
        "run": ["scripts/target_projection.py"],
    },
    {
        "why": "★新台の線を書いても機種行の指紋を消さない（翌朝まで古い記事の文と新しい線が並ぶ）★",
        "file": "scripts/checker_verdict.py",
        "before": "        out.pop(\"targetProjection\", None)\n",
        "after": "        pass\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★生成器が持つ狙い目の欄の書き換えを『消失』として止める（線を直すと育成が止まり続ける）★",
        "file": "scripts/grow_machine.py",
        "before": "    old = _drop_generated_target(old, old_detail)\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★指紋の無い前の記事の狙い目（人や材料が書いたもの）まで消えてよいことにする★",
        "file": "scripts/grow_machine.py",
        "before": "    if not str((old_detail or {}).get(_tp.KEY) or \"\"):\n        return units\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成で2AIの注記・回数の行・交換率ごとの値を持ち越さない（毎朝消える）★",
        "file": "scripts/grow_machine.py",
        "before": "_VERDICT_EXTRA = (\"note\", \"byRate\", \"suru\", \"cycle\")\n",
        "after": "_VERDICT_EXTRA = ()\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★本番の入口が build_detail に machine_row を渡し忘れても見つけない（その入口の記事だけ狙い目が永久に未確認）★",
        "file": "scripts/build_new_article.py",
        "before": "                        if not any(k.arg == \"machine_row\" for k in c.keywords):\n",
        "after": "                        if False:\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★公開の関所が狙い目以外の印の箱を通す★",
        "file": "scripts/publish_new_machine.py",
        "before": "                if \"role\" in b and b.get(\"role\") != \"target\":\n",
        "after": "                if False:\n",
        "run": ["scripts/publish_new_machine.py"],
    },
    {
        "why": "★指紋がそろった新台でも目次の期待値でチェッカーを隠したままにする（ページと食い違っても気づかない）★",
        "file": "scripts/audit_render.py",
        "before": "    hide_tools = cls == \"LEGACY_PREVIEW\" or (is_auto and not _tp14.synced(machine, detail))\n",
        "after": "    hide_tools = cls == \"LEGACY_PREVIEW\" or is_auto\n",
        "run": ["scripts/audit_render.py"],
    },
    # ─── 2026-10-05・更新タスクの自己修正（書き方の違いの理由を受け取る口）───
    {
        "why": "★io を取り込まない（★--wording-why-file が必ず『読めません』で止まり、2AIが決めた書き方の違いを記録できない★）★",
        "file": "scripts/confirmed_values.py",
        "before": "import datetime\nimport io\nimport json\n",
        "after": "import datetime\nimport json\n",
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-10-09・別の記録で直り終えた件を横へよける（repair_journal.supersede） ───
    {
        "why": "★代わりの記録が終わっていなくても横へよけられる（★直っていない件を判断待ちの外へ出せる★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if succ.get(\"state\") != \"DONE\":",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★よける記録の逐語がまだ記事に残っていても横へよけられる（★直っていない誤りが点検済みになる★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if not _gone_ok:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★別の機種の記録を代わりにして横へよけられる（★その機種の判断待ちを、関係の無い直しで消せる★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if str(succ.get(\"slug\") or \"\") != str(rec.get(\"slug\") or \"\"):",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★判断待ちより後の記録まで横へよけられる（★合意や直しの途中の記録を段階の外へ出せる★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if rec.get(\"state\") not in SUPERSEDABLE:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★代わりの直しが公開用の枝に入っていなくても横へよけられる（★出していない直しで判断待ちを消せる★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if not ok_push:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★検査のあいだに公開用の枝が進んでも横へよけられる（★進んだ先で戻った誤りに気づけない★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if not ok_push2 or tip_after != tip:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★よける逐語を扱っていない無関係な直しを代わりにできる（★元の誤りを2AIが判断していないのに判断待ちが消える★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if not _covers(succ, rec.get(\"quote\")):",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★壊れた記録を代わりにして横へよけられる（★自己申告の DONE で判断待ちを消せる★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if _bw_succ:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★壊れた記録を横へよけられる（★壊れた事実が判断待ちの一覧から消える★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if _bw_rec:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★別の検査の記録を代わりにして横へよけられる（★確かめた中身が違う直しで判断待ちを消せる★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if str(succ.get(\"check\") or \"\") != str(rec.get(\"check\") or \"\"):",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★ファイル名と記録の中の番号が違っても横へよけられる（★保存先が中身の番号で決まり、別の生きた記録を上書きする★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if str(rec.get(\"finding_id\") or \"\") != str(fid or \"\"):",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★中身から作り直した番号が違っても横へよけられる（★書き換えられた記録を正しい記録として扱う★）★",
        "file": "scripts/repair_journal.py",
        "before": "                  str(rec.get(\"quote\") or \"\"), str(rec.get(\"where\") or \"\")) != str(fid or \"\"):",
        "after": "                  str(rec.get(\"quote\") or \"\"), str(rec.get(\"where\") or \"\")) != str(fid or \"\") and False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★移動先を「無いときだけ作る」で予約しない（★あいだに作られた控えや既にある控えを上書きする★）★",
        "file": "scripts/repair_journal.py",
        "before": "            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)",
        "after": "            fd = os.open(p, os.O_CREAT | os.O_WRONLY)",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★控えを書く前に生きた記録へよけた後の姿を書く（★途中で失敗すると、未完了なのに横よけ済みの記録が一覧に残る★）★",
        "file": "scripts/repair_journal.py",
        "before": "        _write_closed(_tmp, final)",
        "after": "        _save(final)\n        _write_closed(_tmp, final)",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★よける途中で元の記録が書き換わっても消す（★別の処理が進めた記録を一覧から消す★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if _file_digest(_src) != _src_digest0:",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★TLSの確かめに Mozilla の信頼の束を足さない（★Windowsの置き場が古いと、証明書を更新した出典が『期限切れ』で1件も読めない・2026-10-10のちょんぼりすた★）★",
        "file": "scripts/new_machine_watch.py",
        "before": "            ctx.load_verify_locations(cafile=path)",
        "after": "            pass",
        "run": ["scripts/new_machine_watch.py"],
    },
    {
        "why": "★通信口がその確かめ方を使わない（★束を足した確かめ方を作っても、実際の取得は古い置き場のまま★）★",
        "file": "scripts/new_machine_watch.py",
        "before": "    _GuardedRedirect(), urllib.request.HTTPSHandler(context=TLS_CONTEXT))",
        "after": "    _GuardedRedirect())",
        "run": ["scripts/new_machine_watch.py"],
    },
    {
        "why": "★本物の束の取り出しが常に何も返さない（★certifi が入っていても足されず、Windowsの古い置き場のまま・Codexの指摘4★）★",
        "file": "scripts/new_machine_watch.py",
        "before": "    return certifi.where()",
        "after": "    return None",
        "run": ["scripts/new_machine_watch.py"],
    },
    {
        "why": "★既定の作り方を検証しないコンテキストにする（★期限切れ・別ホストの証明書まで通る・Codexの指摘5★）★",
        "file": "scripts/new_machine_watch.py",
        "before": "def _tls_context(make=ssl.create_default_context, extra=_certifi_bundle):",
        "after": "def _tls_context(make=ssl._create_unverified_context, extra=_certifi_bundle):",
        "run": ["scripts/new_machine_watch.py"],
    },
    {
        "why": "★束が読めなかったことを残さない（★黙って元の置き場へ戻り、原因に気づけない・Codexの指摘1★）★",
        "file": "scripts/new_machine_watch.py",
        "before": "        TLS_STATE[\"state\"] = \"certifi_load_failed:\" + type(e).__name__",
        "after": "        pass",
        "run": ["scripts/new_machine_watch.py"],
    },
    {
        "why": "★証明書の確かめで落ちた理由にTLSの状態を添えない（★『URLError』だけになり原因に気づけない・Codexの指摘1★）★",
        "file": "scripts/new_machine_watch.py",
        "before": "        return \"・証明書の確かめに失敗・TLS=\" + str(TLS_STATE.get(\"state\"))",
        "after": "        return \"\"",
        "run": ["scripts/new_machine_watch.py"],
    },
    {
        "why": "★壊れた certifi を「入っていない」と取り違える（★where() の失敗が no_certifi と記録され、原因を誤る・Codexの2回目の指摘★）★",
        "file": "scripts/new_machine_watch.py",
        "before": "    except ImportError:\n        return None\n    return certifi.where()",
        "after": "        return certifi.where()\n    except Exception:\n        return None",
        "run": ["scripts/new_machine_watch.py"],
    },
    # ─── 2026-10-18・設定1の値が無い表から機械割の幅を作っていた（ssb1）───
    {
        "why": "★表の端より外に値の無い設定があっても機械割の幅を作る（★設定2〜6だけで『98.1%〜110.3%』と全体の幅に見せる・ssb1★）★",
        "file": "scripts/page_decision.py",
        "before": "    if _outer_gap(got[\"value\"], seen):\n        return None\n    return min(nums), max(nums), got",
        "after": "    return min(nums), max(nums), got",
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "★端の内側だけの欠け（設定3だけ無い等）でも幅を作らない（★中の値は端の間に入るのに、正しい幅まで消して育成が止まる★）★",
        "file": "scripts/page_decision.py",
        "before": "        if s not in value and (int(s) < lo or int(s) > hi):",
        "after": "        if s not in value:",
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "★下側の欠けだけを見て、上側（設定6の値が無い）を見落とす（★設定1〜5だけで全体の幅に見せる・Codexの指摘★）★",
        "file": "scripts/page_decision.py",
        "before": "        if s not in value and (int(s) < lo or int(s) > hi):",
        "after": "        if s not in value and int(s) < lo:",
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "★設定1〜6の外の数字（読み違いの7など）も外側の欠けに数える（★読み違い1つで正しい機種の幅が消え、育成が止まる・Codexの指摘★）★",
        "file": "scripts/page_decision.py",
        "before": "        if not s.isdigit() or not 1 <= int(s) <= 6:",
        "after": "        if not s.isdigit():",
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "★消失の判定（知っているか）に設定の名簿を渡さない（★記事に出せない幅を『知っている』と数え、記事と判定書が食い違う★）★",
        "file": "scripts/page_decision.py",
        "before": "        if derived_payout_range(adopted, countable_only=False,\n                                seen=(material or {}).get(\"setting_labels_seen\")):",
        "after": "        if derived_payout_range(adopted, countable_only=False):",
        "run": ["scripts/page_decision.py"],
    },
    {
        "why": "★記事の基本スペックの表を作るときに設定の名簿を渡さない（★本番の入口だけ守りが外れ、ssb1 の幅がそのまま出る★）★",
        "file": "scripts/build_new_article.py",
        "before": "    _pr2 = payout_range_view(adopted, material.get(\"setting_labels_seen\"))",
        "after": "    _pr2 = payout_range_view(adopted)",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★基本情報表を作るときに設定の名簿を渡さない（★表の片方だけ幅が出て、基本スペックと食い違う★）★",
        "file": "scripts/build_new_article.py",
        "before": "    if (_pr := payout_range_view(adopted, material.get(\"setting_labels_seen\"))):",
        "after": "    if (_pr := payout_range_view(adopted)):",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★2AIが落としてよいと決めた事実を数えずに止め続ける（★答える口が無く、3回目で運営者へ質問が飛ぶ★）★",
        "file": "scripts/grow_machine.py",
        "before": "        if _ok.get(c, 0) > 0:\n            _ok[c] -= 1\n            continue\n        _rest.append(c)\n",
        "after": "        _rest.append(c)\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★落としてよいの控えを、判断者・理由・記事の指紋を確かめずに事実の消失へ効かせる★",
        "file": "scripts/grow_machine.py",
        "before": "    _ng = accept_loss_problems(dict(rec, slug=slug), old_detail)\n    if _ng:\n        return ()\n",
        "after": "    _ng = []\n    if _ng:\n        return ()\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★本番の入口が、2AIの落としてよいの控えを事実の消失の関所へ渡し忘れる（★試験の上だけで直った姿になる★）★",
        "file": "scripts/grow_machine.py",
        "before": "    out[\"problems\"] += claims_grew(cur.get(\"page_decision\"), mat,\n                                   accepted_lost_claims(slug, old_detail))\n",
        "after": "    out[\"problems\"] += claims_grew(cur.get(\"page_decision\"), mat)\n",
        "run": ["scripts/grow_machine.py"],
    },
    # ★★書く直前の再確認は、計画で集めた材料をそのまま使う（2026-10-25・更新タスクの自己修正）★★
    {
        "why": "★書く直前の再確認が、計画の材料の控えを渡さず材料なしで見直す"
               "（★名鑑から読んだ値が『消える』と出て、育成が書く直前で必ず止まる＝dmm_5089・dmm_5136★）★",
        "file": "scripts/grow_machine.py",
        "before": "        again = plan_one(slug, gather=_regather(got),\n",
        "after": "        again = plan_one(slug, gather=lambda *a, **k: {\"material\": None, \"problems\": []},\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★書く直前の再確認に渡す材料集めが、控えがあっても空の材料を返す"
               "（★配線だけ残って中身が直す前と同じになる★）★",
        "file": "scripts/grow_machine.py",
        "before": "            return copy.deepcopy(snap)\n",
        "after": "            return {\"material\": None, \"problems\": []}\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★計画の材料の控えが、写しを作らず None を返す"
               "（★再確認がまた材料なしになり、書く直前で必ず止まる・Codexの指摘★）★",
        "file": "scripts/grow_machine.py",
        "before": "        return copy.deepcopy(got)\n",
        "after": "        return None\n",
        "run": ["scripts/grow_machine.py"],
    },
    # ★★節を丸ごと消す・表の行を消す（2026-10-25・運営者「至急直して」）★★
    {
        "why": "★消す行が決定の before と違っても消す（★記事が変わったあとの古い判断で別の行を消す★）★",
        "file": "scripts/decide_now.py",
        "before": "    if row != a.get(\"before\"):\n",
        "after": "    if False:\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★消す節・行の数値を名指しさせない（★同じ数値がほかに残ると、最後の数え直しも素通りする★）★",
        "file": "scripts/decide_now.py",
        "before": "            if _miss_n:\n                result[\"problems\"].append(\n                    \"消す節・行の数値は",
        "after": "            if False:\n                result[\"problems\"].append(\n                    \"消す節・行の数値は",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★節や行を消すとき、2AIの理由を求めない（★意味の判断が記録に残らない★）★",
        "file": "scripts/decide_now.py",
        "before": "            if len(_mw) < 15:\n                result[\"problems\"].append(\n                    \"節や行を丸ごと消すときは",
        "after": "            if False:\n                result[\"problems\"].append(\n                    \"節や行を丸ごと消すときは",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★消す節の中を同じ決定で直しても通す（★直したものが消えるのに「直した」と報告する★）★",
        "file": "scripts/decide_now.py",
        "before": "        if k not in OUTSIDE_KINDS and si in _dsec:\n",
        "after": "        if False:\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★書くときに節・行を消し忘れる（★見るだけでは消えて見え、書くと残る★）★",
        "file": "scripts/decide_now.py",
        "before": "        _apply_whole(d, plan)\n        # ★★新台で土台の欄",
        "after": "        # ★★新台で土台の欄",
        "run": ["scripts/decide_now.py"],
    },
    # ★★チェッカーの欄を消す・注記を書き換える（2026-10-25）★★
    {
        "why": "★欄を全部消す決定を通す（★チェッカーごと消す道具になる★）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if not [k for k in have if k not in {str(x) for x in drops}]:\n",
        "after": "    if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★注記に公開データに無い数字を書かせる（★2AIが数字を作れる★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        made = [n + u for n, u in _dn_num.numbers_with_unit(text) if (n, u) not in allowed]\n",
        "after": "        made = []\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★消すと決めた欄の中身を残す（★宣言から外れても値が残り、どこかの画面に出る★）★",
        "file": "scripts/checker_verdict.py",
        "before": "    for k in drops:\n        ck.pop(k, None)\n",
        "after": "    for k in drops:\n        pass\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★注記の before をいまの注記と照らさない（★あとから直された注記を古い判断で上書きする・review258★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if any(str(x.get(\"note\") or \"\") not in (str(nt.get(\"before\") or \"\"), text) for x in places):\n",
        "after": "        if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★欄や注記を消して無くなる数値を名指しさせない（★線の数字が黙って消える・review258★）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if _lost:\n        return [f\"{slug}: 当てると機種データからも記事からも無くなる数値があります: \"\n",
        "after": "    if False:\n        return [f\"{slug}: 当てると機種データからも記事からも無くなる数値があります: \"\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★欄を直す決定の一覧の文に、作った数字を書かせる（★review258★）★",
        "file": "scripts/checker_verdict.py",
        "before": "            if _made:\n                ng.append(\"一覧の文に、今の文にも残る欄の線にも無い数字があります: \"\n",
        "after": "            if False:\n                ng.append(\"一覧の文に、今の文にも残る欄の線にも無い数字があります: \"\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★消える数字を、作り直す前の姿で比べる（★一覧の文の作り直しで消える数字を見逃す・review259★）★",
        "file": "scripts/checker_verdict.py",
        "before": "    _fm, _fa = _final_form(slug, m, after)\n",
        "after": "    _fm, _fa = after, (json.loads(_art) if _art else None)\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★もう書いた注記を before と違うとして断る（★途中で止まったあと、同じ決定で収束できない・review259★）★",
        "file": "scripts/checker_verdict.py",
        "before": "not in (str(nt.get(\"before\") or \"\"), text) for x in places):\n",
        "after": "not in (str(nt.get(\"before\") or \"\"),) for x in places):\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★欄を直したあと、交換率の無い機種で一覧の文を作り直さない（★検査では残る数字が実際には消える・review260★）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if _rebuild_target_text() != 0:\n        return 1\n    print(f\"{slug}: 欄を直しました",
        "after": "    if rate_keys(new) and _rebuild_target_text() != 0:\n        return 1\n    print(f\"{slug}: 欄を直しました",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★新しい欄を足しても、足した欄の一覧に残さない（★突き合わせの検査が想定を合わせられず、無人タスクが止まる★）★",
        "file": "scripts/checker_verdict.py",
        "before": "    _added = sorted(_mode_keys(new) - _mode_keys(ms[i]))\n",
        "after": "    _added = []\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★足した欄の一覧を書けなくても、機種行だけ書く（★一覧と機種行が食い違ったまま残る★）★",
        "file": "scripts/checker_verdict.py",
        "before": "            print(f\"★書きません★: 足した欄の一覧を書けません（{type(e).__name__}: {e}）\")\n            return 1\n",
        "after": "            print(f\"★書きません★: 足した欄の一覧を書けません（{type(e).__name__}: {e}）\")\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★一度足した欄は、消したあと足し直しても記録しない（★足し直した欄が永久に想定に入らず、無人タスクが止まる・review274★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if mode_latest(slug, k) != \"add\":\n",
        "after": "        if not any(x[\"slug\"] == slug and x[\"mode\"] == k for x in rows):\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★2AIが足した欄を「元からのチェッカー」と数える（★チェッカーが新しく付いた機種の2つ目の欄で、機種数が合わなくなる・review274★）★",
        "file": "scripts/checker_verdict.py",
        "before": "had_checker=bool(_baseline_keys(slug, _mode_keys(ms[i]))))\n",
        "after": "had_checker=bool(_mode_keys(ms[i])))\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★よその機種に新しい違反があると、直した分も基準値から外せない（★直した違反が戻っても気づけない・2026-10-29★）★",
        "file": "scripts/style_check.py",
        "before": "        now = now & want\n",
        "after": "        if extra:\n            raise SystemExit(\"★増えているので書き直せません★\")\n",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★新しい違反も基準値に取り込む（★新しい違反が次から「新しい」と出なくなる・2026-10-29★）★",
        "file": "scripts/style_check.py",
        "before": "        now = now & want\n",
        "after": "        now = now | want\n",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★箇条書きの項目を文として数える（★新台の「解析待ちの項目」が毎回違反になる・2026-10-29★）★",
        "file": "scripts/style_check.py",
        "before": "    if line.strip().startswith(\"・\") and \"。\" not in line:\n        return\n",
        "after": "",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★太字の項目名を長さでラベルから外す（★新台のゲーム性の行が違反になる・2026-10-29★）★",
        "file": "scripts/style_check.py",
        "before": "    if _BOLD_LABEL.match(str(line)):\n        return True\n",
        "after": "",
        "run": ["scripts/style_check.py"],
    },
    {
        "why": "★受け取った表記の変化を確かめ直しの前に当てない（★DMMの確かめ直しで止まり、受け取っても牙狼が育たない・review 9fe1f3b5 の1★）★",
        "file": "scripts/grow_machine.py",
        "before": "            out[fld] = afters.pop()\n",
        "after": "            pass\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★確定値の記録を出どころにしても、記事に無い数字として断る（★2AIが2社で確かめた正しい値を足せない・2026-10-29★）★",
        "file": "scripts/decide_now.py",
        "before": "                    _from_conf = True\n",
        "after": "                    _from_conf = False\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★確定値の記録のメモ欄（出典と照合していない数字）まで出どころに入れる（★未照合の数字を記事に足せる・review confirmed の1★）★",
        "file": "scripts/decide_now.py",
        "before": "                if str(k).startswith(\"_\") or k in skip:\n",
        "after": "                if False:\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★確定値の記録を、機種名の形を確かめずに読む（★別の場所の記録を出どころにできる・2026-10-29★）★",
        "file": "scripts/decide_now.py",
        "before": "    if not isinstance(field, str) or not field.strip() or not re.fullmatch(r\"[a-z0-9_]+\", slug or \"\"):\n",
        "after": "    if not isinstance(field, str):\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★「送れない形」の送り先を認める例外を本番でも効かせる（★本番の push 先の確認が弱くなる・review d5de★）★",
        "file": "scripts/prepush_gate.py",
        "before": "            if url.startswith(_TEST_COPY_NO_PUSH) and os.environ.get(\"UCHIDOKORO_TEST_COPY\") == \"1\":\n",
        "after": "            if url.startswith(_TEST_COPY_NO_PUSH):\n",
        "run": ["scripts/prepush_gate.py"],
    },
    {
        "why": "★試験の写しの「送れない形」の送り先を、中身を見ずに通す（★別の置き場へ向いていても気づかない・2026-10-29★）★",
        "file": "scripts/prepush_gate.py",
        "before": "                url = url[len(_TEST_COPY_NO_PUSH):]\n",
        "after": "                continue\n",
        "run": ["scripts/prepush_gate.py"],
    },
    {
        "why": "★受け取りを続けて当てる（★A→B と B→A を受け取ると元へ戻り、確かめ直しで止まり続ける・review c299 の1★）★",
        "file": "scripts/grow_machine.py",
        "before": "    return out[\"announced_name\"], out[\"manufacturer_id\"]\n",
        "after": "    for f, b, a in sorted(accepted or ()):\n        if f == \"manufacturer_id\" and b == out[\"manufacturer_id\"]:\n            out[\"manufacturer_id\"] = a\n    return out[\"announced_name\"], out[\"manufacturer_id\"]\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★メーカー表記が変わったときに2AIへ問わない（★受け取る口があっても誰も使わない・review 9fe1f3b5 の1★）★",
        "file": "scripts/grow_machine.py",
        "before": "        out[\"questions\"] += maker_change_questions(slug, maker, vo[\"problems\"])\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★本人性の段が上がっただけで育成を止める（★ゴジラ対エヴァ2が育たない・2026-10-29★）★",
        "file": "scripts/grow_machine.py",
        "before": "            if k == \"identity_tier\" and _TIER_RANK.get(b, 0) > _TIER_RANK.get(a, 99):\n                continue\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★本人性の段が下がっても通す（★確認が弱くなったのに育てる・2026-10-29★）★",
        "file": "scripts/grow_machine.py",
        "before": "_TIER_RANK.get(b, 0) > _TIER_RANK.get(a, 99)",
        "after": "_TIER_RANK.get(b, 0) != _TIER_RANK.get(a, 99)",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★2AIが受け取った表記の変化でも育成を止める（★牙狼が育たない・2026-10-29★）★",
        "file": "scripts/grow_machine.py",
        "before": "            if (k, a, b) in accepted:\n                continue\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★本人性の受け取りの控えを読むときに判断者・理由を確かめない（★1人の判断で本人性の変化が通る・2026-10-29★）★",
        "file": "scripts/grow_machine.py",
        "before": "        if isinstance(r, dict) and not identity_change_problems(dict(r, slug=slug)):\n",
        "after": "        if isinstance(r, dict) and r.get(\"field\") and r.get(\"before\") and r.get(\"after\"):\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★設定示唆の札の文字を直せない（★2AIが決めても札の誤りが残る・2026-10-29★）★",
        "file": "scripts/decide_now.py",
        "before": "    if (isinstance(cell, dict) and isinstance(cell.get(\"text\"), str)\n",
        "after": "    if (False and isinstance(cell, dict) and isinstance(cell.get(\"text\"), str)\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★札の文字を直すと強さの印（badge）が消える（★示唆の強さが画面から消える・2026-10-29★）★",
        "file": "scripts/decide_now.py",
        "before": "        row[ci] = dict(row[ci], text=text)\n",
        "after": "        row[ci] = {\"text\": text}\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★ひらがなを単位と読む（★文末だけの直しを「数値が変わる」として断り、朝タスクが見送り続ける・2026-10-29★）★",
        "file": "scripts/decide_now.py",
        "before": "    return len(c) == 1 and \"ぁ\" <= c <= \"ゟ\"\n",
        "after": "    return False\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★書く段の数値の読み方でひらがなを単位と読む（★文末だけの直しが書く段で断られる・review 3fe0c78e の1★）★",
        "file": "scripts/decide_now.py",
        "before": "        if tail in _TAIL_DELIMS or _is_kana(tail):\n",
        "after": "        if tail in _TAIL_DELIMS:\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★セルを名指ししても本文を先に探す（★本文が書き換わり、札は元のまま「直した」と報告する・review 3fe0c78e の2★）★",
        "file": "scripts/decide_now.py",
        "before": "            body = [] if cell_target(where) else (sec.get(\"body\") or [])\n",
        "after": "            body = sec.get(\"body\") or []\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★2AIがもう答えた天井の候補も毎朝問いにする（★記録済み・読み違いと控え済みでも同じ問いが出続ける・2026-10-29★）★",
        "file": "scripts/add_machine_run.py",
        "before": "    return [mb for mb in rows if not _answered(mb)]\n",
        "after": "    return rows\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★読み違いの控えを、読んだ先が変わっても効かせる（★新しい出典に載った天井の問いが消える・review efdd1f8f の1★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        return any(f in dis and bool(urls) and urls <= dis[f] for f in fs_all)",
        "after": "        return any(f in dis for f in fs_all)",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★読み違いの控えを読むときに判断者・理由・読んだ先を確かめない（★壊れた控えで問いが消える・review efdd1f8f の2★）★",
        "file": "scripts/ceiling_dismiss.py",
        "before": "        if decision_problems({\"slug\": slug, \"field\": fld, **{k: rec.get(k) for k in (\"by\", \"why\", \"urls\")}}):\n",
        "after": "        if False:\n",
        "run": ["scripts/ceiling_dismiss.py"],
    },
    {
        "why": "★型式名の食い違いを、2AIの控えを見ずに通す（★別の機種の資料が混ざっても止まらない・2026-12-03★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        return _mcs.accepted(slug, pairs)\n",
        "after": "        return True\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★型式名の控えを、いま食い違っている集まりと比べずに効かせる（★新しい型式名が増えても止まらない・2026-12-03★）★",
        "file": "scripts/model_code_same.py",
        "before": "    return {(x[\"url\"], norm(x[\"code\"])) for x in rec[\"pages\"]} == pairs\n",
        "after": "    return True\n",
        "run": ["scripts/model_code_same.py"],
    },
    {
        "why": "★型式名が同じ機種という控えを1人の判断で受け取る（★2AIの組がそろわないのに止まらない・2026-12-03★）★",
        "file": "scripts/model_code_same.py",
        "before": "            or _cv.judges_pair(by) is None or not _cv.judges_exact(by)):\n",
        "after": "            or not by):\n",
        "run": ["scripts/model_code_same.py"],
    },
    {
        "why": "★天井の候補の読み違いを1人の判断で控える（★2AIの組がそろわないのに問いが消える・2026-10-29★）★",
        "file": "scripts/ceiling_dismiss.py",
        "before": "    if _cv.judges_pair(dec.get(\"by\")) is None or not _cv.judges_exact(dec.get(\"by\")):\n",
        "after": "    if not dec.get(\"by\"):\n",
        "run": ["scripts/ceiling_dismiss.py"],
    },
    {
        "why": "★欄が入った機種に、欄の出ない NO_BOX も数える（★進み具合が実際より多く見える・2026-10-29★）★",
        "file": "scripts/mode_queue.py",
        "before": "if str(tried[s].get(\"result\", \"\")) == \"APPLIED\"})\n",
        "after": "if str(tried[s].get(\"result\", \"\")) in DONE_RESULTS})\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★2AIへの問いからモードの定義を外す（★高確・シナリオをモードに数えるかで2AIが割れ、欄が入らない・2026-10-29★）★",
        "file": "scripts/mode_ask.py",
        "before": "★★「モード」の定義★★",
        "after": "★★モードについて★★",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★回数の行の線を変えても、画面に出る注記の古い数字を見ない（★「0スルーは300G基準」が残る・review 772ffbb3 の1／530a18be の1と2★）★",
        "file": "scripts/checker_verdict.py",
        "before": "                ng += _stale_note_problems(\n                    f\"{tag}（{r or '交換率なし'}）\", v.get(\"note\"),\n",
        "after": "                ng += [] if True else _stale_note_problems(\n                    f\"{tag}（{r or '交換率なし'}）\", v.get(\"note\"),\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★直下と modeData の回数の表を丸ごと比べずに通す（★書かない行まで片方の値で上書きされる・review 772ffbb3 の2★）★",
        "file": "scripts/checker_verdict.py",
        "before": "                                _mask_rows(_top[k], md.get(\"rows\")) != _mask_rows(_alt[k], md.get(\"rows\"))\n",
        "after": "                                (\"rows\" not in md and _top[k] != _alt[k])\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★回数と同じ数字なら単位を見ずに注記へ通す（★1スルーの行に「1%」を作れる・review 772ffbb3 の3★）★",
        "file": "scripts/checker_verdict.py",
        "before": "                made = [n + u for n, u in _dn_num.numbers_with_unit(nt)\n                        if (n, u) not in ok_n and (n, u) != (str(cnt), cnt_unit)] + g_written(nt, checker_unit(m))\n",
        "after": "                made = [n + u for n, u in _dn_num.numbers_with_unit(nt)\n                        if (n, u) not in ok_n and n != str(cnt)] + g_written(nt, checker_unit(m))\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★トップの機種一覧でコメントの中もリンクと数える（★一覧を丸ごとコメントにしても監査が通る・review 772ffbb3 の4★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "    body = _COMMENT_RE.sub(\"\", html[a:b])\n",
        "after": "    body = html[a:b]\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★トップの機種一覧で大文字・改行つきの <a を数えない（★決まった形でないリンクが紛れ込む・review 772ffbb3 の4★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if len(_ANY_A_RE.findall(body)) != len(slugs):\n",
        "after": "    if body.count(\"<a \") != len(slugs):\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★トップの機種一覧が空でも通す（★全記事へのリンクが消えても監査が黙る・2026-10-29★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if not slugs:\n        ng.append(\"トップの機種一覧にリンクが1本もありません\")\n",
        "after": "",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★トップの機種一覧の死にリンクを見ない（★消えた機種へのリンクが残る・2026-10-29★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "        if s not in known:\n",
        "after": "        if False:\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★トップの機種一覧に決まった形でないリンクを許す（★外へのリンクを紛れ込ませられる・2026-10-29★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "        ng.append(\"トップの機種一覧に、決まった形でないリンクがあります\")\n",
        "after": "        pass\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★回数の行の決定を検査しない（★無い回数・作った注記の数字がそのまま書かれる・2026-10-29★）★",
        "file": "scripts/checker_verdict.py",
        "before": "        ng += rows_problems(tag, md, _mu, key, rates, limit, why, nums)\n",
        "after": "",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★回数の行を当てない（★2AIが決めても書けず、決定が黙って捨てられる・2026-10-29★）★",
        "file": "scripts/checker_verdict.py",
        "before": "            conf = _apply_rows(conf, md[\"rows\"])\n",
        "after": "            pass\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★書いたあとの回数の行の筋を見ない（★交換率が良いほうが深い行・段の順が逆の行が書かれる・2026-10-29★）★",
        "file": "scripts/checker_verdict.py",
        "before": "    out += row_view_problems(_after, dec, m)\n",
        "after": "",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★行の直下の値の段の順を見ない（★交換率ごとの値に隠れた逆順が、行の無い交換率で画面に出る・2026-10-29★）★",
        "file": "scripts/checker_verdict.py",
        "before": "            views = [(\"\", {k: v for k, v in row.items() if k != \"byRate\"})] + [\n",
        "after": "            views = [] + [\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★回数の行の注記に作った数字を許す（★出典にも線にも無い数字が読者に出る・2026-10-29★）★",
        "file": "scripts/checker_verdict.py",
        "before": "                ok_n = _row_nums_allowed(m, [old.get(\"note\")], after_vals, nums, cnt)\n                made = [n + u for n, u in _dn_num.numbers_with_unit(nt)\n                        if (n, u) not in ok_n and (n, u) != (str(cnt), cnt_unit)] + g_written(nt, checker_unit(m))\n",
        "after": "                made = []\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★試験の中の「いま」を固定しない（★材料の期限が過ぎた日から、中身と関係なく自己試験が落ちる★）★",
        "file": "scripts/claim_ledger.py",
        "before": "        _now_utc = lambda: _dt.datetime(2026, 8, 1, 0, 0, 0)\n",
        "after": "        _now_utc = self._keep\n",
        "run": ["scripts/claim_ledger.py", "scripts/claim_reconcile.py"],
    },
    {
        "why": "★最終更新日：消えた版を飛ばす（★消して同じ中身で戻したとき、消す前の古い日付が出る・review282★）★",
        "file": "scripts/updated_dates.py",
        "before": "            c = d if d in (MISSING, BROKEN) else _canon(d, drop=(\"updated\",))\n",
        "after": "            if d in (MISSING, BROKEN):\n                continue\n            c = _canon(d, drop=(\"updated\",))\n",
        "run": ["scripts/updated_dates.py"],
    },
    {
        "why": "★最終更新日：在るのに読めない版を「無い」と読む（★古い日付のまま正常に終わる・review283★）★",
        "file": "scripts/updated_dates.py",
        "before": "        raise RuntimeError(f\"{sha[:8]}:{path} を読めません: {r.stderr.decode('utf-8', 'replace')[:200]}\")\n",
        "after": "        return MISSING\n",
        "run": ["scripts/updated_dates.py"],
    },
    {
        "why": "★モードの欄：人気の機種を先にしない（★読者の多い機種ほど後回しになる★）★",
        "file": "scripts/mode_queue.py",
        "before": "    return pop + [s for s in alive if s not in pop]\n",
        "after": "    return alive\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モードの欄：進んでいなくても止まっていると言わない（★2か月1件も入らず誰も気づかなかった形に戻る★）★",
        "file": "scripts/mode_queue.py",
        "before": "            stalled = gap >= STALL_DAYS\n",
        "after": "            stalled = False\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モードの欄：控えがあれば反映が失敗していても済み扱いにする（★その機種が二度と選ばれない・review285★）★",
        "file": "scripts/mode_queue.py",
        "before": "    return {s for s in decided if str((tried.get(s) or {}).get(\"result\", \"\")) in DONE_RESULTS}\n",
        "after": "    return set(decided)\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モードの欄：失敗を記録しただけで「進んだ」と数える（★毎朝失敗しても番人が気づかない・review285★）★",
        "file": "scripts/mode_queue.py",
        "before": "                if str(v.get(\"result\", \"\")) in DONE_RESULTS), default=\"\")\n",
        "after": "                ), default=\"\")\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モードの欄：表示を UTF-8 に固定しない（★記録が壊れたとき🟠を出せず終了コード1＝🟡と取り違える・review286★）★",
        "file": "scripts/mode_queue.py",
        "before": "            _st.reconfigure(encoding=\"utf-8\", errors=\"replace\")\n",
        "after": "            pass\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モードの欄：本文の写しを改行の自動変換つきで読み戻す"
               "（★本文の「\\r」が改行に化けて指紋が合わず、1件も控えられない＝2026-10-27★）★",
        "file": "scripts/mode_verdict.py",
        "before": "    with open(p, encoding=\"utf-8\", newline=\"\") as f:\n",
        "after": "    with open(p, encoding=\"utf-8\") as f:\n",
        "run": ["scripts/mode_verdict.py"],
        "issues": [],
    },
    {
        "why": "★育成：モード・ゾーンの欄を作り直した記事へ持ち越さない"
               "（★欄を入れた新台が毎朝「前の内容が消える」と数えられ、3回目で運営者へメール＝2026-10-28★）★",
        "file": "scripts/grow_machine.py",
        "before": "    if prev is None:\n        return\n    titles = [s.get(\"title\") if isinstance(s, dict) else \"\" for s in secs]\n",
        "after": "    if True:\n        return\n    titles = [s.get(\"title\") if isinstance(s, dict) else \"\" for s in secs]\n",
        "run": ["scripts/grow_machine.py"],
        "issues": [],
    },
    {
        "why": "★育成：本体（plan_one）がモード・ゾーンの欄の持ち越しを呼ばない（関数だけの試験は緑のまま＝罠③）★",
        "file": "scripts/grow_machine.py",
        "before": "    carry_mode_section(old_detail, detail)\n",
        "after": "    pass\n",
        "run": ["scripts/grow_machine.py"],
        "issues": [],
    },
    # ─── 2026-10-30・朝タスクが残した3つの直せない形（区切り・札の印・閉じられない記録） ───
    {
        "why": "★確定値：4桁以上の数を、けた区切りの書き方（1,200G）で探さない"
               "（★2AIが一致しても星矢のAT間天井を記録できなかった＝2026-10-30★）★",
        "file": "scripts/confirmed_values.py",
        "before": "        forms.append(f\"{int(t):,}\")",
        "after": "        pass",
        "run": ["scripts/confirmed_values.py"],
        "issues": [],
    },
    {
        "why": "★記事直し：札の強さの印を、決めた値に書き換えない（★2AIが決めた強さが記事に入らない★）★",
        "file": "scripts/decide_now.py",
        "before": "            row[ci][\"badge\"] = badge",
        "after": "            pass",
        "run": ["scripts/decide_now.py"],
        "issues": [],
    },
    {
        "why": "★記事直し：札の強さの印に、決まった5つ以外の値を受け取る（★読者のページで描けない印が入る★）★",
        "file": "scripts/decide_now.py",
        "before": "    if a.get(\"badge\") not in _gb._BADGE_VALUES:",
        "after": "    if False:",
        "run": ["scripts/decide_now.py"],
        "issues": [],
    },
    {
        "why": "★記事直し：札の強さの印を、2AIの理由（meaning_why）なしで変えられる★",
        "file": "scripts/decide_now.py",
        "before": "    if len(str(a.get(\"meaning_why\") or \"\").strip()) < 15:",
        "after": "    if False:",
        "run": ["scripts/decide_now.py"],
        "issues": [],
    },
    {
        "why": "★記事直し：札のセルを名指ししていない決定の強さの印を断らない（★黙って捨てられ、直したと記録される★）★",
        "file": "scripts/decide_now.py",
        "before": "        if \"badge\" in a and not (a[\"op\"] == \"replace\" and cell_target(str(a.get(\"where\") or \"\"))):",
        "after": "        if False:",
        "run": ["scripts/decide_now.py"],
        "issues": [],
    },
    {
        "why": "★再検査：札の強さの印が決めた値でなくても合格にする（★直っていない記録を閉じる★）★",
        "file": "scripts/recheck.py",
        "before": "    if cell.get(\"badge\") != badge:",
        "after": "    if False:",
        "run": ["scripts/recheck.py"],
        "issues": [],
    },
    {
        "why": "★再検査：記事データに指摘の文が残っていても「消えた」と答える（★直っていない記録を閉じる★）★",
        "file": "scripts/recheck.py",
        "before": "    if text in raw:\n        return _result(FAIL, \"指摘された文がまだ記事データに残っています\"",
        "after": "    if False:\n        return _result(FAIL, \"指摘された文がまだ記事データに残っています\"",
        "run": ["scripts/recheck.py"],
        "issues": [],
    },
    {
        "why": "★直しの記録：2AIの片方だけの判断で記録を閉じられる★",
        "file": "scripts/repair_journal.py",
        "before": "    if _cv.judges_pair(sorted(who)) is None:\n        raise JournalError(\n            \"閉じるには",
        "after": "    if False:\n        raise JournalError(\n            \"閉じるには",
        "run": ["scripts/repair_journal.py"],
        "issues": [],
    },
    {
        "why": "★直しの記録：判断待ちの記録を検査なし（none）で閉じられる（★直したかを誰も確かめない★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if check == \"none\" and (rec.get(\"state\") not in RESOLVE_WITHOUT_CHECK or not commit):",
        "after": "    if False:",
        "run": ["scripts/repair_journal.py"],
        "issues": [],
    },
    {
        "why": "★直しの記録：閉じるときの検査が落ちても閉じる★",
        "file": "scripts/repair_journal.py",
        "before": "        if not ok_g:\n            raise JournalError(f\"検査 {check} で確かめられません: {why_g}\")",
        "after": "        if False:\n            raise JournalError(f\"検査 {check} で確かめられません: {why_g}\")",
        "run": ["scripts/repair_journal.py"],
        "issues": [],
    },
    {
        "why": "★直しの記録：閉じる検査のあいだに公開用の枝が進んでも閉じる（★確かめたのと別の中身で閉じる★）★",
        "file": "scripts/repair_journal.py",
        "before": "    if tip_after != tip:\n        raise JournalError(\n            f\"検査のあいだに公開用の枝が変わりました",
        "after": "    if False:\n        raise JournalError(\n            f\"検査のあいだに公開用の枝が変わりました",
        "run": ["scripts/repair_journal.py"],
        "issues": [],
    },
    {
        "why": "★直しの記録：2AIで閉じた記録を、記事が変わっても立て直さない（★同じ誤りが再発しても二度と直せない★）★",
        "file": "scripts/repair_journal.py",
        "before": "        if got.get(\"state\") in (ESCALATED, \"DONE\", WITHDRAWN, RESOLVED):",
        "after": "        if got.get(\"state\") in (ESCALATED, \"DONE\", WITHDRAWN):",
        "run": ["scripts/repair_journal.py"],
        "issues": [],
    },
    {
        "why": "★直しの記録：逐語を確かめない検査（機種だけを見る文体の検査など）で閉じられる（★逐語が残ったまま閉じる・Codex★）★",
        "file": "scripts/repair_journal.py",
        "before": "        if need != {\"slug\", \"text\"}:",
        "after": "        if False:",
        "run": ["scripts/repair_journal.py"],
        "issues": [],
    },
    {
        "why": "★直しの記録：閉じたときの公開記事のままで見つけ直すと立て直す（★毎朝同じ記録が判断待ちに戻る・Codex★）★",
        "file": "scripts/repair_journal.py",
        "before": "            if got.get(\"state\") == RESOLVED \\",
        "after": "            if False and got.get(\"state\") == RESOLVED \\",
        "run": ["scripts/repair_journal.py"],
        "issues": [],
    },
    {
        "why": "★直しの記録：合意に札の場所と決めた印を残さない（★札の印の直しが閉じる段で必ず止まる・Codex★）★",
        "file": "scripts/repair_journal.py",
        "before": "        _rc[\"args\"] = _extra",
        "after": "        pass",
        "run": ["scripts/repair_journal.py"],
        "issues": [],
    },
    {
        "why": "★直しの記録：閉じる段の再検査に、合意で残した引数を渡さない（★札の印の直しが閉じる段で必ず止まる・Codex★）★",
        "file": "scripts/repair_journal.py",
        "before": "        if _k not in (\"slug\", \"text\"):\n            args[_k] = _v",
        "after": "        if False:\n            args[_k] = _v",
        "run": ["scripts/repair_journal.py"],
        "issues": [],
    },
    {
        "why": "★直しの記録：札の印を直す決定に、行を消す操作を混ぜて合意できる（★閉じる段で別の札を見て永久に落ちる・Codex★）★",
        "file": "scripts/repair_journal.py",
        "before": "        if _shift:\n            raise JournalError(",
        "after": "        if False:\n            raise JournalError(",
        "run": ["scripts/repair_journal.py"],
        "issues": [],
    },
    # ─── 2026-11-04・ちょんぼりすたが名指しで拒否（据え置き）───
    {
        "why": "★断られる前に確かめた出典も取りに行く（★403で30機種・143件の記録が全部止まる★）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if kept_without_refetch(url, (src or {}).get(\"verified_at\")):\n                continue",
        "after": "            if False:\n                continue",
        "run": ["scripts/confirmed_values.py"],
        "issues": [],
    },
    {
        "why": "★据え置きの日より後に確かめた出典まで据え置く（★断られた後の記録が確かめられないまま通る★）★",
        "file": "scripts/confirmed_values.py",
        "before": "    return v[:10] < keep\n",
        "after": "    return True\n",
        "run": ["scripts/confirmed_values.py"],
        "issues": [],
    },
    {
        "why": "★BLOCKED でない先（使ってよい出典）まで据え置く（★取り直しの確かめが黙って消える★）★",
        "file": "scripts/confirmed_values.py",
        "before": "    if conf.get(\"status\") != \"BLOCKED\" or not keep:",
        "after": "    if not keep:",
        "run": ["scripts/confirmed_values.py"],
        "issues": [],
    },
    {
        "why": "★相手の拒否でやめた名鑑の投稿欄の決まりを捨てる（★手元の本文から投稿欄が落ちない★）★",
        "file": "scripts/user_area.py",
        "before": "        if not isinstance(c, dict) or c.get(\"status\") not in (\"ACTIVE\",\n                                                               \"OFF_REFUSED\",",
        "after": "        if not isinstance(c, dict) or c.get(\"status\") not in (\"ACTIVE\",",
        "run": ["scripts/user_area.py"],
        "issues": [],
    },
    {
        "why": "★使うのをやめた名鑑（OFF_REFUSED）の巡回先まで通信の検査にかける（★名簿の食い違いで止まる★）★",
        "file": "scripts/automation_policy.py",
        "before": "            if str(conf.get(\"status\") or \"\").startswith(\"OFF_\"):",
        "after": "            if conf.get(\"status\") == \"OFF_TOS\":",
        "run": ["scripts/automation_policy.py"],
        "issues": [],
    },
    {
        "why": "★断られてやめた発行者（ちょんぼりすた）を票の鍵でも数えない（★断られる前に確かめた143件が1出典に格下げ★）★",
        "file": "scripts/source_lineage.py",
        "before": "                                 \"p-world\", \"lin-p-world\"})",
        "after": "                                 \"p-world\", \"lin-p-world\", \"vote:chonborista\", \"chonborista\"})",
        "run": ["scripts/source_lineage.py"],
        "issues": [],
    },
    # ─── 2026-11-05・本文の段落を節と番号で名指しして直す（朝タスクの自己修正）───
    {
        "why": "★本文の段落を名指ししても、別の節の同じ文字を書き換える（★名指しした節を確かめない★）★",
        "file": "scripts/decide_now.py",
        "before": "                if si != _bt[0]:\n                    continue\n",
        "after": "                if False:\n                    continue\n",
        "run": ["scripts/decide_now.py"],
        "issues": [],
    },
    # ─── 2026-11-05・噂の欄（公式の否定を取り消し線で示す・rumor_verdict）───
    {
        "why": "★噂の欄の外の取り消し線を通す（★天井や狙い目に線が引かれ「否定された」と読める★）★",
        "file": "scripts/rumor_format.py",
        "before": "    if not in_rumor:\n        return \"取り消し線（~~）は噂の欄だけに使えます\"",
        "after": "    if False:\n        return \"取り消し線（~~）は噂の欄だけに使えます\"",
        "run": ["scripts/rumor_format.py"],
        "issues": [],
    },
    {
        "why": "★公式でない否定にも取り消し線を引く（★ライターの否定が公式の否定として出る★）★",
        "file": "scripts/rumor_format.py",
        "before": "    if \"公式\" not in b:",
        "after": "    if False:",
        "run": ["scripts/rumor_format.py"],
        "issues": [],
    },
    {
        "why": "★未来の日付の否定を通す（★まだ起きていない否定が出る★）★",
        "file": "scripts/rumor_format.py",
        "before": "    if d > (today or jst_today()):",
        "after": "    if False:",
        "run": ["scripts/rumor_format.py"],
        "issues": [],
    },
    {
        "why": "★記事データの lead・表・ほかの欄の ~~ を見逃す（★噂の欄の外で線が引かれる★）★",
        "file": "scripts/rumor_format.py",
        "before": "        out.append(f\"{where.lstrip('.')}: 取り消し線（~~）は噂の欄だけに使えます\")",
        "after": "        pass",
        "run": ["scripts/rumor_format.py"],
        "issues": [],
    },
    {
        "why": "★否定の行の一部を記事直しが書き換えられる（★取り消し線だけ外れて否定された噂が戻る★）★",
        "file": "scripts/rumor_format.py",
        "before": "            if t in ln:\n",
        "after": "            if False:\n",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★記事直し（decide_now）が否定の行の守りを呼ばない（★言い換えで取り消し線が消える★）★",
        "file": "scripts/decide_now.py",
        "before": "        _tp = _rfm.touches_denied(d, [a.get(\"before\"), a.get(\"text\"), a.get(\"after\")])",
        "after": "        _tp = \"\"",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★噂の引用が読んだページの写しに無くても通す（★言うだけで噂が載る★）★",
        "file": "scripts/rumor_verdict.py",
        "before": "    if _norm(s.get(\"quote\")) not in _norm(body):",
        "after": "    if False:",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★噂の文の数値を引用と照らさない（★数字を作って載せる★）★",
        "file": "scripts/rumor_verdict.py",
        "before": "    if miss:\n        return \"噂の文の数値が引用にありません",
        "after": "    if False:\n        return \"噂の文の数値が引用にありません",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★否定済みの行を書き換え・否定し直せる（★取り消し線が外れる★）★",
        "file": "scripts/rumor_verdict.py",
        "before": "        if _rf.is_denied(b):\n            probs.append(f\"{tag}: すでに否定の印が付いた噂です",
        "after": "        if False:\n            probs.append(f\"{tag}: すでに否定の印が付いた噂です",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★判断したときから記事が変わっていても書く（★古い判断で今の記事を上書きする★）★",
        "file": "scripts/rumor_verdict.py",
        "before": "    if not isinstance(want, str) or want != now_sha:",
        "after": "    if False:",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★段落を分けるときに文を変えられる（★分割の名目で中身が変わる★）★",
        "file": "scripts/rumor_verdict.py",
        "before": "            if \"\".join(parts) != b:",
        "after": "            if False:",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★判断者の組を見ない（★ひとりで決めた噂が載る★）★",
        "file": "scripts/rumor_verdict.py",
        "before": "    if not _judges_ok(dec.get(\"by\")):",
        "after": "    if False:",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★噂の文のタグを通す（★記事データに HTML が入る★）★",
        "file": "scripts/rumor_verdict.py",
        "before": "    if re.search(r\"[<>]\", t):",
        "after": "    if False:",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★事前に作るページで取り消し線を描かない（★JSが描く前と後で否定の表示が変わる★）★",
        "file": "scripts/build_machine_pages.py",
        "before": "    return re.sub(r\"~~([^~]+?)~~\", r\"<del>\\1</del>\", out)",
        "after": "    return out",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★事前に作るページで記事データの改行の印を文字のまま出す（★読者とGoogleに「<br>」が見え、JSが描いた後と表示が変わる★）★",
        "file": "scripts/build_machine_pages.py",
        "before": "    out = safe_tags(esc(text))",
        "after": "    out = esc(text)",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★要約の箱・基本情報で使う、改行の印を戻す部品を空にする（★31機種の要約の箱に「<br>」の文字が出る★）★",
        "file": "scripts/build_machine_pages.py",
        "before": "    return _SAFE_TAG_ESC.sub(_one, escaped)",
        "after": "    return escaped",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★否定の印の行を、取り消した本文に戻さず文体を見る（★否定を付けるたびに古い違反が消えて新しい違反が出る・Codex review290★）★",
        "file": "scripts/style_check.py",
        "before": "    if _rf.is_denied(line):\n        line = _rf.denied_body(line)",
        "after": "    if False:\n        line = _rf.denied_body(line)",
        "run": ["scripts/rumor_verdict.py"],
        "issues": [],
    },
    {
        "why": "★ポチポチくんの控えを出どころにしても、記事に無い数字として断る（★2社一致の設定別の確率を記事へ足せず、記事は未確認のまま・2026-11-07★）★",
        "file": "scripts/decide_now.py",
        "before": "                    _from_conf = _from_pochi = True\n",
        "after": "                    _from_conf = _from_pochi = False\n",
        "run": ["scripts/decide_now.py"],
        "issues": [],
    },
    {
        "why": "★ポチポチくんの控えの注記の数字まで出どころに入れる（★照合していない数字を記事に足せる・2026-11-07★）★",
        "file": "scripts/decide_now.py",
        "before": "        row = rates.get(rate_key)\n",
        "after": "        row = dict(rates.get(rate_key) or {}, note=str(((data.get(\"configs\") or {}).get(slug) or {}).get(\"note\")))\n",
        "run": ["scripts/decide_now.py"],
        "issues": [],
    },
    # ─── 2026-11-07・CIを5台に分けて同時に走らせる（壊し方の分担）──────
    #   ★mutation_check.py 自身を壊すものは、目印を文字列の足し算で作る★
    #   （そのまま書くと、この一覧の中の行が目印に当たって「目印が2件」になる）
    {
        "why": "★壊し方を台に配る式をずらす（4台目に何も配られず、4分の1が黙って試されない）★",
        "file": "scripts/mutation_check.py",
        "before": "    return (int(i) - 1) % SH" + "ARDS + 1\n",
        "after": "    return (int(i) - 1) % (SH" + "ARDS - 1) + 1\n",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★絞り込みで受け持ちの台を見ない（4台が全部を回し、40分の非常ベルで切られる）★",
        "file": "scripts/mutation_check.py",
        "before": "    if shard is not None and shard_" + "of(i) != shard:\n",
        "after": "    if Fal" + "se:\n",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★CIで分担の指定が無くても止めない（全部を回して非常ベルで切られ、原因が分からない）★",
        "file": "scripts/mutation_check.py",
        "before": '        if str(environ.get("GITHUB_ACT' + 'IONS") or "") == "true":\n',
        "after": "        if Fal" + "se:\n",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★ワークフローの台の並びを比べない（台を1つ消しても気づかない）★",
        "file": "scripts/mutation_check.py",
        "before": "        if got != wa" + "nt:\n",
        "after": "        if Fal" + "se:\n",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★自己試験の工程に壊し方の道具が残っていても見逃す（5台全部で回ってしまう）★",
        "file": "scripts/mutation_check.py",
        "before": '    elif "mutation_check.py" in m.gro' + 'up(1):\n',
        "after": "    elif Fal" + "se:\n",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★壊し方の道具を分担なしで呼んでいても見逃す★",
        "file": "scripts/mutation_check.py",
        "before": '    if len(calls) != 1 or "--shard-env MUT_SHARD" not in cal' + 'ls[0]:\n',
        "after": "    if Fal" + "se:\n",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★分担の工程が台0でも動く形を見逃す（台0で MUT_SHARD=0 になり止まる）★",
        "file": "scripts/mutation_check.py",
        "before": '    elif not re.search(r"^\\s*if:\\s*matrix\\.shard != 0\\s*$", m2.gro' + 'up(1), re.M):\n',
        "after": "    elif Fal" + "se:\n",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★本物のワークフローから台を1つ消す（その台の分が黙って試されなくなる）★",
        "file": ".github/workflows/pages-rehearsal.yml",
        "before": "        shard: [0, 1, 2, 3, 4]\n",
        "after": "        shard: [0, 1, 2, 3]\n",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★CI再現が、分担つきの呼び出しの本数を見ない（手元で分担の工程を流せない形を通す）★",
        "file": "scripts/ci_repro.py",
        "before": "    if len(names) != 1:\n",
        "after": "    if False:\n",
        "run": ["scripts/ci_repro.py"],
    },
    {
        "why": "★matrix の exclude を見ない（台の並びはそのままで、台4の分が黙って試されない・Codexの指摘）★",
        "file": "scripts/mutation_check.py",
        "before": '    if re.search(r"(?i)(?<![A-Za-z0-9_-])(?:exclude|include)(?![A-Za-z0-9_-])", bo' + 'dy):\n',
        "after": "    if Fal" + "se:\n",
        "run": ["scripts/mutation_check.py"],
    },
    # ★★等価前提の印を外す決定（2026-11-08・karakuri2 で画面に「（等価）」が残った）★★
    {
        "why": "★等価前提の印を外すと決めても、機種行から印が消えない（画面に「（等価）」が残る）★",
        "file": "scripts/checker_verdict.py",
        "before": '        ck.pop("equivOnly", None)\n',
        "after": "        pass\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★等価前提の印を付ける向き（true）も受け取る（外す道具が印を付ける道具になる）★",
        "file": "scripts/checker_verdict.py",
        "before": '    if _eq and dec.get("equiv_only") is not False:\n',
        "after": "    if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★0 や文字の \"false\" でも印を外せる（外す向きの false だけ受け取る決まりがゆるむ）★",
        "file": "scripts/checker_verdict.py",
        "before": '    if _eq and dec.get("equiv_only") is not False:\n',
        "after": '    if _eq and dec.get("equiv_only") not in (False, 0, "false"):\n',
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★印がもう無い機種で同じ決定を断る（書いたあと作り直しで止まると、再実行で収束しない・Codex）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if not drops and not notes and not _eq:\n",
        "after": ('    if _eq and ck.get("equivOnly") is not True:\n'
                  '        ng.append("equiv_only: 印がありません")\n'
                  "    if not drops and not notes and not _eq:\n"),
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★equiv_only を書かない決定でも等価前提の印を外す（関係のない注記の直しで画面が変わる）★",
        "file": "scripts/checker_verdict.py",
        "before": '    if dec.get("equiv_only") is False:\n        ck.pop("equivOnly", None)\n',
        "after": '    if True:\n        ck.pop("equivOnly", None)\n',
        "run": ["scripts/checker_verdict.py"],
    },
    # ★★リセット時お得な順（2026-11-09・reset_ev）★★
    {
        "why": "★マイナスの金額を、引用に無いのに通す（桁や数字の違う金額）★",
        "file": "scripts/reset_ev.py",
        "before": '        return re.search(r"[%s] ?%s円" % (re.escape(_MINUS), n), t) is not None\n',
        "after": "        return True\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★プラスの金額を、引用ではマイナスでも通す（符号の取り違え）★",
        "file": "scripts/reset_ev.py",
        "before": '        if not before or before[-1] not in _MINUS + "△":\n',
        "after": "        if True:\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★取り直した本文に無い引用で記録する★",
        "file": "scripts/reset_ev.py",
        "before": '        if flat(rec["quotes"][k]) not in body:\n',
        "after": "        if False:\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット後の表かを見ない（通常時の表の値で並べる）★",
        "file": "scripts/reset_ev.py",
        "before": '                if not any(w in flat(q["title"]) for w in ("リセット", "設定変更")):\n',
        "after": "                if False:\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★並び順を金額の小さい順にする★",
        "file": "scripts/reset_ev.py",
        "before": '    recs.sort(key=lambda x: (-int(x[1]["ev_yen"]), x[0]))\n',
        "after": '    recs.sort(key=lambda x: (int(x[1]["ev_yen"]), x[0]))\n',
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★並び順を書けなかったとき、控えを戻さない（控えと並び順が食い違う）★",
        "file": "scripts/reset_ev.py",
        "before": "            _replace_bytes(store_path, old_s)\n",
        "after": "            pass\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★同じ機種が2回ある並び順をそのまま読む★",
        "file": "scripts/reset_ev.py",
        "before": "    if len(set(order)) != len(order):\n",
        "after": "    if False:\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★確かめた機種の取り直しに枠が回らない（失敗のやり直しだけを選ぶ）★",
        "file": "scripts/reset_ev.py",
        "before": "        mixed += failed[i:i + 1] + redo[i:i + 1]\n",
        "after": "        mixed += failed[i:i + 1]\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★なな徹を読まずに「値が無い」と記録する★",
        "file": "scripts/reset_ev.py",
        "before": "        elif not any(_site_of(x) == SITE_ORDER[0] for x in s):\n",
        "after": "        elif False:\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★控えが消えたのを最初の日と取り違え、公開中の並び順を作り直してしまう★",
        "file": "scripts/reset_ev.py",
        "before": "        if read_order(order_path):\n",
        "after": "        if False:\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★一度も成功しないまま止まっていても知らせない★",
        "file": "scripts/reset_ev.py",
        "before": '    base = last or store.get("started") or ""\n',
        "after": "    base = last\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★お得な順の欄を、並び順ではなく表C（狙える幅）の順で出す★",
        "file": "scripts/build_hub_pages.py",
        "before": "    return [by[s] for s in order if s in by][:RESET_SHOWN]\n",
        "after": "    return [by[s] for s in by if s in order][:RESET_SHOWN]\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★ランキングの一覧（期待値ランキングを含む）を、手書きの文として検査する（並べた数値で止まる）★",
        "file": "scripts/build_hub_pages.py",
        "before": '        for key in ("pre", "list"):\n',
        "after": '        for key in ("pre",):\n',
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★期待値ランキングで、確かめた機種が無いときに何も書かない（空の表だけのページになる）★",
        "file": "scripts/build_hub_pages.py",
        "before": '        table_block.append(f\'      <p class="hint-text">{md(prose["empty_text"])}</p>\')\n',
        "after": "        pass\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★お得な順の並び順・道具を変えても、早見表の点検が呼ばれない★",
        "file": "scripts/pre_push_check.py",
        "before": '            "assets/data/reset-ev-order.json", "scripts/reset_ev.py")\n',
        "after": "            )\n",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★ポチポチくん：小役の差を探した記録が無くても、自動の機種を探す番にしない（当たり回数だけで固まる）★",
        "file": "scripts/pochipochi.py",
        "before": "    if not rec:\n        return \"小役の差を2AIでまだ探していない\"\n",
        "after": "    if not rec:\n        return None\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：「見つからない」と控えた機種を二度と探し直さない（解析があとから出ても入らない）★",
        "file": "scripts/pochipochi.py",
        "before": "        if days >= KO_RECHECK_DAYS:\n",
        "after": "        if False:\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：EXTEND で今ある項目を上書きできる（確かめた表を別の値に差し替えられる）★",
        "file": "scripts/pochipochi.py",
        "before": "    p += config_problems(merged_config(cur, d))\n",
        "after": "    pass\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：EXTEND で足す表を独立2出典と照合しない（数字を作れる）★",
        "file": "scripts/pochipochi.py",
        "before": "    if d[\"decision\"] in (\"ADD\", \"EXTEND\", \"TAKE_OVER\"):\n        p += support_problems(d, sources)\n",
        "after": "    if d[\"decision\"] in (\"ADD\", \"TAKE_OVER\"):\n        p += support_problems(d, sources)\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：KO_CHECK で表を書き換えられる★",
        "file": "scripts/pochipochi.py",
        "before": "        if extra:\n            p.append(f\"KO_CHECK では表を書きません: {sorted(extra)}\")\n",
        "after": "        pass\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：表の無い機種に EXTEND / KO_CHECK を通す★",
        "file": "scripts/pochipochi.py",
        "before": "    if d[\"decision\"] in (\"EXTEND\", \"KO_CHECK\") and cur is None:\n",
        "after": "    if False:\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：控えの小役の確認の記録が壊れていても読む★",
        "file": "scripts/pochipochi.py",
        "before": "                or rec.get(\"result\") not in KO_RESULTS\n",
        "after": "                or False\n",
        "run": ["scripts/pochipochi.py"],
    },
    # ─── 2026-11-10・朝タスクの自己修正（出玉率の「97.8 %」） ───
    {
        "why": "★確定値：「97.8%」を、数と%のあいだに空白のある書き方（97.8 %）で探さない"
               "（★2AIが2社一致を確かめても喰霊-零-Reの出玉率を記録できなかった＝2026-11-10★）★",
        "file": "scripts/confirmed_values.py",
        "before": "        forms.append(t[:-1] + \" %\")",
        "after": "        pass",
        "run": ["scripts/confirmed_values.py"],
        "issues": [],
    },
    # ─── 2026-11-10・新台の「狙い目の根拠・ヤメ時・立ち回り」を2AIが書く（derived_sections） ───
    {
        "why": "★書く欄：記事に載っていない数値を通す（数字を作れる）★",
        "file": "scripts/derived_sections.py",
        "before": "                if (tok, unit) in pairs or (unit == \"\" and tok in toks):\n",
        "after": "                if True:\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★書く欄：機種IDなど identity の数字を「載っている事実」に数える★",
        "file": "scripts/derived_sections.py",
        "before": "_SKIP_ROW_KEYS = (\"identity\", \"page_decision\")",
        "after": "_SKIP_ROW_KEYS = (\"page_decision\",)",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★書く欄：旧形式の機種にも書ける（人が書いた欄を上書きする）★",
        "file": "scripts/derived_sections.py",
        "before": "    if not _pd.is_auto(row or {}):\n",
        "after": "    if False:\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★書く欄：判断したときと記事が変わっていても書く★",
        "file": "scripts/derived_sections.py",
        "before": "    if dec.get(\"source_sha256\") != now_sha:\n",
        "after": "    if False:\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★書く欄：ページを作り直せなくても記事を戻さない（記事とページが食い違う）★",
        "file": "scripts/derived_sections.py",
        "before": "            _write_atomic(p, raw)\n",
        "after": "            pass\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★書く欄：3つの欄以外にも書ける★",
        "file": "scripts/derived_sections.py",
        "before": "    if len(set(titles)) != len(titles) or any(t not in TITLES for t in titles):\n",
        "after": "    if len(set(titles)) != len(titles):\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★書く欄：未確認の決まり文句を書いて「埋めた」ことにできる★",
        "file": "scripts/derived_sections.py",
        "before": "    if t.strip() in _pending_texts():\n",
        "after": "    if False:\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★書く欄：書けないと答えた機種を翌日にまた割り当てる（毎朝同じ所で止まる）★",
        "file": "scripts/derived_sections.py",
        "before": "        if t.get(\"result\") in RESULTS and at > cut:\n",
        "after": "        if False:\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★書く欄：だれも書こうとしていなくても番人が知らせない★",
        "file": "scripts/derived_sections.py",
        "before": "    if days >= STALL_DAYS:\n",
        "after": "    if False:\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★育成：2AIが書いた3欄を、作り直しで「未確認」に戻す★",
        "file": "scripts/grow_machine.py",
        "before": "        if old is None or not _ds.is_pending(s) or _ds.is_pending(old):\n            continue\n",
        "after": "        if True:\n            continue\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：書いた3欄の持ち越しを呼ばない★",
        "file": "scripts/grow_machine.py",
        "before": "    carry_written_sections(old_detail, detail, machine)\n    out[\"problems\"] += claims_grew(",
        "after": "    out[\"problems\"] += claims_grew(",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★育成：狙い目・天井などの欄が変わっても書いた3欄を持ち越す（古い線の根拠・立ち回りが残る・Codex指摘）★",
        "file": "scripts/grow_machine.py",
        "before": "    if written_basis(old_detail) != written_basis(detail):\n        return\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：書いた欄の数値が記事から消えても持ち越す（古い天井が残る）★",
        "file": "scripts/grow_machine.py",
        "before": "        if not all(nu in pairs or (nu[1] == \"\" and nu[0] in toks) for nu in nums):\n            continue\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：持ち越さなかった書く欄を「消えた」と数えて育成を止める★",
        "file": "scripts/grow_machine.py",
        "before": "    old = _drop_reverted_written(old, new_detail)\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：検索に載った新台には、空いている欄を埋める問いを出さない（天井が空のまま導入日を迎える）★",
        "file": "scripts/grow_machine.py",
        "before": "        return out + indexed_gap_questions(slug, complete=complete, urls=urls)\n",
        "after": "        return out\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：検索に載った新台の空欄の問いに「当サイトの狙い目」まで入れる（線の問いと二重になる）★",
        "file": "scripts/grow_machine.py",
        "before": "                or s.get(\"title\") == _tp.SECTION_TITLE:\n            continue\n",
        "after": "                or False:\n            continue\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★モード・ゾーン：済んだ機種を二度と見直さない（導入直後の表が固定される）★",
        "file": "scripts/mode_queue.py",
        "before": "        if gap >= recheck_days(rows.get(s), today):\n",
        "after": "        if False:\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モード・ゾーン：新台の見直しを後ろに回す（旧機種が100以上あり何か月も回ってこない）★",
        "file": "scripts/mode_queue.py",
        "before": "    rest = [s for s in head + never + old + rest_due if s not in retry]\n",
        "after": "    rest = [s for s in never + old + head + rest_due if s not in retry]\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★記事の点検：2AIに表のセル（基本スペックの表など）を渡さない★",
        "file": "scripts/decide_now.py",
        "before": "                         \"rows\": [list(r) for r in (t.get(\"rows\") or []) if isinstance(r, list)]}\n",
        "after": "                         \"rows\": []}\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★記事の点検：2AIに設定示唆の札（type=settei の rows）を渡さない★",
        "file": "scripts/decide_now.py",
        "before": "             \"rows\": [list(r) for r in (sec.get(\"rows\") or []) if isinstance(r, list)]}\n",
        "after": "             \"rows\": []}\n",
        "run": ["scripts/decide_now.py"],
    },
    # ─── 2026-11-10・更新されないもの（残り）A〜J ───
    {
        "why": "★育成：空欄が無くなった新台を、新台期間でも見ない（朝の点検も見ないので誰も見ない）★",
        "file": "scripts/grow_machine.py",
        "before": "        if in_new_window(str(m.get(\"release_date\") or \"\"), _dt.date.today()):\n            return \"\"\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：導入前の新台を、空欄が無ければ見ない★",
        "file": "scripts/grow_machine.py",
        "before": "    return today < start or is_new_machine(release, today)\n",
        "after": "    return is_new_machine(release, today)\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：2AIが受け取った導入日の変化（延期）を当てずに確かめ直す（延期で止まったまま）★",
        "file": "scripts/grow_machine.py",
        "before": "    afters = {a for f, b, a in (accepted or ()) if f == \"market_release_date\" and b == old_release}\n",
        "after": "    afters = set()\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：導入日が変わって止まっても、延期として受け取るかの問いを出さない★",
        "file": "scripts/grow_machine.py",
        "before": "        out[\"questions\"] += release_change_questions(slug, old_release, vo[\"problems\"])\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★線：1つの欄に線があると、線の無い欄を聞かない★",
        "file": "scripts/checker_verdict.py",
        "before": "        miss = modes_without_line(m)\n        if not miss:\n            return []\n",
        "after": "        miss = []\n        if not miss:\n            return []\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★線：「線を引かない」の控えが日がたっても切れない★",
        "file": "scripts/checker_verdict.py",
        "before": "    if ((today or _dtn.date.today()) - at).days > NO_LINE_RECHECK_DAYS:\n",
        "after": "    if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★天井：読み違いの控えが日がたっても切れない★",
        "file": "scripts/ceiling_dismiss.py",
        "before": "        if (today - at).days > RECHECK_DAYS:\n            continue\n",
        "after": "",
        "run": ["scripts/ceiling_dismiss.py"],
    },
    {
        "why": "★待ち行列：外した機種を控えずに捨てる（二度と拾わない）★",
        "file": "scripts/pending_machines.py",
        "before": "        data.setdefault(\"gave_up\", {})[qid] = dict(it, gave_up_at=today[:10])\n",
        "after": "",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：外した機種を戻すとき試した回数を0にしない（戻した晩にまた外れて試さない）★",
        "file": "scripts/pending_machines.py",
        "before": "        back[\"runs\"] = 0\n",
        "after": "",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：導入から1年を過ぎた機種もいつまでも戻す★",
        "file": "scripts/pending_machines.py",
        "before": "        if age is None or age > REVIVE_LIMIT_DAYS:\n",
        "after": "        if age is None:\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★ポチポチくん：手書きの機種を確かめ直す番にしない★",
        "file": "scripts/pochipochi.py",
        "before": "        if recheck_due(store, \"hand_checked\", slug, today, turn):\n",
        "after": "        if False:\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：「設定差なし」の機種を確かめ直す番にしない★",
        "file": "scripts/pochipochi.py",
        "before": "        if recheck_due(store, \"diff_checked\", slug, today, turn):\n",
        "after": "        if False:\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：TAKE_OVER で手書きの表を消さずに自動の表を足す（同じ機種が2つになる）★",
        "file": "scripts/pochipochi.py",
        "before": "                base_html = remove_static_block(html, slug)\n",
        "after": "                base_html = html\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：TAKE_OVER の表を独立2出典と照合しない★",
        "file": "scripts/pochipochi.py",
        "before": "    if d[\"decision\"] in (\"ADD\", \"EXTEND\", \"TAKE_OVER\"):\n",
        "after": "    if d[\"decision\"] in (\"ADD\", \"EXTEND\"):\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★昔からの機種の導入日：並べ替えが控えの導入日を読まない★",
        "file": "scripts/reorder_machines.py",
        "before": "            got = _lr.release_for(str(m.get(\"slug\") or \"\"))\n",
        "after": "            got = \"\"\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔からの機種の導入日：形の違う値（未定など）も控える★",
        "file": "scripts/legacy_release.py",
        "before": "        if not _REL_RE.match(rel):\n            failed.append",
        "after": "        if False:\n            failed.append",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔からの機種の導入日：だれも取りに行っていなくても番人が知らせない★",
        "file": "scripts/legacy_release.py",
        "before": "    if days >= STALL_DAYS:\n        return f\"導入日の無い",
        "after": "    if False:\n        return f\"導入日の無い",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★固定ページの見直し：ポチポチくんの画面の自動の区画を直しても断らない★",
        "file": "scripts/fix_static_text.py",
        "before": "    return _pp.check_problems(new, store)\n",
        "after": "    return []\n",
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★出典の控え：隔離中の控えを並べない（戻す道が呼ばれない）★",
        "file": "scripts/machine_sources.py",
        "before": "            if not quarantined(rec) or orphaned(s, rec):\n",
        "after": "            if True:\n",
        "run": ["scripts/machine_sources.py"],
    },
    # ─── 2026-11-10・A〜J への Codex の指摘（実害4件）の直し ───
    {
        "why": "★育成：DMMだけが導入日を変えても、出典が同じなら見送る（延期を見逃す・Codex指摘）★",
        "file": "scripts/grow_machine.py",
        "before": "    if now and now != old and not release_refined(old, now):\n",
        "after": "    if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：機種ページが年月まででも確かめ済みの日付で進む直しを外す（日が載るまで育たない）★",
        "file": "scripts/grow_machine.py",
        "before": "    if _chk_release == old_release and month_of_confirmed_day(_chk_release, vo.get(\"release\"), url):\n",
        "after": "    if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：受け取り済みの別の導入日にも、機種ページが年月までのまま書き換える★",
        "file": "scripts/grow_machine.py",
        "before": "    if _chk_release == old_release and month_of_confirmed_day(",
        "after": "    if month_of_confirmed_day(",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：2AIの判断を見ずに、同じ月なら登録の日付のまま進む★",
        "file": "scripts/grow_machine.py",
        "before": "    if verdict(mid, d, p) != \"CONFIRM\":\n        return False\n    return (lookup",
        "after": "    return (lookup",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：導入カレンダーだけ日付が変わっても、前に確かめた日付のまま進む★",
        "file": "scripts/grow_machine.py",
        "before": "    return (lookup or _amr_md.calendar_lookup)(mid, d) == d\n",
        "after": "    return True\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：2AIが受け取った導入日がまだ当たっていなくても見送る★",
        "file": "scripts/grow_machine.py",
        "before": "    if accepted_release(old, accepted) != old:\n",
        "after": "    if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：見送りの判定に導入日の変化を入れない★",
        "file": "scripts/grow_machine.py",
        "before": "                        and not confirmed_drift(slug) and not _rd and not _td):\n",
        "after": "                        and not confirmed_drift(slug) and not _td):\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：導入日の受け取りを差し替えない（2回の延期で後の値が2つになり当たらない・Codex指摘）★",
        "file": "scripts/grow_machine.py",
        "before": "    if dec[\"field\"] == \"market_release_date\":\n",
        "after": "    if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★新台の点検：試し直しで戻した機種を🔴にする（戻した翌朝に毎回🔴・Codex指摘）★",
        "file": "scripts/add_machine_health.py",
        "before": "        if _rel_a and not far_from_release(_rel_a, today) and not it.get(\"revived_at\"):\n",
        "after": "        if _rel_a and not far_from_release(_rel_a, today):\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★昔からの機種の導入日：結び付けを取り消しても控えの導入日を残す（別の機種の日付が残る・Codex指摘）★",
        "file": "scripts/legacy_release.py",
        "before": "        if not u or u != d[\"machines\"][s].get(\"url\"):\n",
        "after": "        if False:\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★育成：書く直前の確かめ直しに導入日を渡さない（延期だけの日は書けない・Codex指摘）★",
        "file": "scripts/grow_machine.py",
        "before": "                         verify=lambda *a, **k: {\"problems\": [], \"release\": _planned_release},\n",
        "after": "                         verify=lambda *a, **k: {\"problems\": [], \"release\": \"\"},\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★新台の記事：リセットの恩恵が無いと確かめても朝一・リセットの欄に書かない★",
        "file": "scripts/build_new_article.py",
        "before": "    if \"朝一・リセット情報\" not in boxes and _state(\"reset_state\") == \"NONE\":\n",
        "after": "    if False:\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★新台の記事：CZが無いと確かめてもCZの欄に書かない★",
        "file": "scripts/build_new_article.py",
        "before": "    if \"確認できたCZ\" not in boxes and _state(\"cz_state\") == \"NONE\":\n",
        "after": "    if False:\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★新台の記事：天井が無いと確かめても狙い目の欄に書かない★",
        "file": "scripts/build_new_article.py",
        "before": "    if _tp.SECTION_TITLE not in boxes and _cs_v == \"NONE\":\n",
        "after": "    if False:\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★新台の記事の契約：CZが無いの決まり文句だけの箱を拒む★",
        "file": "scripts/build_new_article.py",
        "before": "                and body != [CZ_NONE_TEXT]:\n",
        "after": "                and True:\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★新台の題名：狙い目が出ていても「天井・狙い目」と名乗らない★",
        "file": "scripts/build_new_article.py",
        "before": "    if target_shown:\n        return f\"{name} 天井・狙い目\"\n",
        "after": "    if False:\n        return f\"{name} 天井・狙い目\"\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★モードの見直し：導入前の機種まで7日おきにする★",
        "file": "scripts/mode_queue.py",
        "before": "    return RECHECK_NEW if 0 <= age <= NEW_DAYS else RECHECK_OLD\n",
        "after": "    return RECHECK_NEW if age <= NEW_DAYS else RECHECK_OLD\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モードの見直し：1日の件数の上限を外す（まだやっていない機種の枠を食う）★",
        "file": "scripts/mode_queue.py",
        "before": "    head = due_new[:RECHECK_PER_DAY]\n    rest_due = due_new[RECHECK_PER_DAY:] + due_old\n",
        "after": "    head = due_new\n    rest_due = due_old\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モードの進み具合：まだやっていない機種が7日進まなくても止まっているとしない★",
        "file": "scripts/mode_queue.py",
        "before": "            stalled = stalled or _gap_new >= NEW_STALL_DAYS\n",
        "after": "            stalled = stalled\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★モードの記録：初めて済んだ日を残さない★",
        "file": "scripts/mode_queue.py",
        "before": "        rec[\"first_done_at\"] = first\n",
        "after": "        pass\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★Xの投稿待ち：同じ機種・同じ種類を二重に入れる★",
        "file": "scripts/x_post_queue.py",
        "before": "        if it[\"slug\"] == slug and it[\"mode\"] == mode:\n",
        "after": "        if False:\n",
        "run": ["scripts/x_post_queue.py"],
    },
    {
        "why": "★Xの投稿待ち：失敗しても30分あけずにすぐ再挑戦する★",
        "file": "scripts/x_post_queue.py",
        "before": "            cur[\"due\"] = (now + _dt.timedelta(minutes=RETRY_MIN)).isoformat()\n",
        "after": "            cur[\"due\"] = now.isoformat()\n",
        "run": ["scripts/x_post_queue.py"],
    },
    {
        "why": "★Xの投稿待ち：何回失敗してもあきらめない★",
        "file": "scripts/x_post_queue.py",
        "before": "            if cur[\"tries\"] >= MAX_TRIES:\n",
        "after": "            if False:\n",
        "run": ["scripts/x_post_queue.py"],
    },
    {
        "why": "★通称・タイプ：判断したときの値といまの値の照合を外す★",
        "file": "scripts/machine_meta.py",
        "before": "    if list(dec.get(\"before_aliases\") or []) != list(row.get(\"aliases\") or []) \\\n",
        "after": "    if False \\\n",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★通称・タイプ：機種名そのものを通称に入れる★",
        "file": "scripts/machine_meta.py",
        "before": "    if str(row.get(\"name\") or \"\") in al:\n",
        "after": "    if False:\n",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★育成：2AIが決めた通称・タイプを作り直しで空に戻す★",
        "file": "scripts/grow_machine.py",
        "before": "        if not new_row.get(k) and old_row.get(k):\n",
        "after": "        if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★昔の機種の導入日：結び付けの一覧でランキングの候補外を先にしない★",
        "file": "scripts/legacy_release.py",
        "before": "    return [s for s in out if s not in ranked] + [s for s in out if s in ranked]\n",
        "after": "    return out\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：確かめて30日たっていない機種も毎日取り直す★",
        "file": "scripts/legacy_release.py",
        "before": "                continue\n            cands.append((s, u))\n",
        "after": "                pass\n            cands.append((s, u))\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★育成：検索向けの題名を決め直さない★",
        "file": "scripts/grow_machine.py",
        "before": "    set_seo_title(machine, detail, mat)\n",
        "after": "    pass\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：題名の変化を書く理由に数えない（既にある新台の題名が直らない）★",
        "file": "scripts/grow_machine.py",
        "before": "        out.append(\"検索向けの題名が変わります\")\n",
        "after": "        pass\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★ページの題名：狙い目が出ていない日も「狙い目」と名乗る★",
        "file": "scripts/build_machine_pages.py",
        "before": "            if title == _bna.seo_title(name, True, True) and not _tpj.synced(machine, detail):\n",
        "after": "            if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★ページの説明文：導入日に「（公式確認）」を付ける★",
        "file": "scripts/build_machine_pages.py",
        "before": "                + (f\"登場時期は{release_jp}。\" if release_jp else \"\"))\n        return title, desc\n",
        "after": "                + (f\"登場時期は{release_jp}（公式確認）。\" if release_jp else \"\"))\n        return title, desc\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成の問い：表の一部だけが確認中の欄を聞かない★",
        "file": "scripts/grow_machine.py",
        "before": "        elif has_unconfirmed(slug, {\"sections\": [s]}):\n",
        "after": "        elif False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★Xの投稿待ち：訂正の告知を受け付ける（運営者が不要と決めた）★",
        "file": "scripts/x_post_queue.py",
        "before": "MODES = (\"promotion\", \"new\")",
        "after": "MODES = (\"promotion\", \"correction\", \"new\")",
        "run": ["scripts/x_post_queue.py"],
    },
    {
        "why": "★根拠3欄：旧形式の記事（人が書いた欄）も未確認へ戻す★",
        "file": "scripts/derived_sections.py",
        "before": "    if not _pd.is_auto(row or {}) or written_basis(old_detail) == written_basis(new_detail):\n",
        "after": "    if written_basis(old_detail) == written_basis(new_detail):\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★モード・ゾーンの反映：表が変わっても根拠3欄を戻さない★",
        "file": "scripts/mode_apply.py",
        "before": "    reverted = _ds.revert_if_basis_changed(detail, out, _ds._row(slug))\n",
        "after": "    reverted = []\n",
        "run": ["scripts/mode_apply.py"],
    },
    {
        "why": "★根拠3欄の割り当て：一部だけ書けた機種を毎朝選ぶ★",
        "file": "scripts/derived_sections.py",
        "before": "        if t.get(\"result\") == \"WRITTEN\" and t.get(\"left\") and at > cut:\n",
        "after": "        if False:\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★根拠3欄の割り当て：未確認の欄が増えても3日待たせる★",
        "file": "scripts/derived_sections.py",
        "before": "            if not grew:\n                continue\n",
        "after": "            continue\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★ポチポチくん：小役ありと決めた機種を二度と確かめ直さない★",
        "file": "scripts/pochipochi.py",
        "before": "        if days >= KO_HAS_RECHECK_DAYS:\n",
        "after": "        if False:\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★待ち行列：戻すとき止まった回数を数え直さない（翌朝に必ず鳴る）★",
        "file": "scripts/pending_machines.py",
        "before": "        back[\"blocker_streak\"] = 0\n",
        "after": "",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★出典の控え：Codexの代役の名前を判断者として断る★",
        "file": "scripts/machine_sources.py",
        "before": "    bad = [x for x in who if x not in JUDGES and x not in _cvj.STANDIN_JUDGES]\n",
        "after": "    bad = [x for x in who if x not in JUDGES]\n",
        "run": ["scripts/machine_sources.py"],
    },
    {
        "why": "★通称・タイプ：一覧をロックの外で読む（別機種の更新を古い値へ戻す・Codex指摘）★",
        "file": "scripts/machine_meta.py",
        "before": "    try:\n        with _pub._OnlyOne():\n            rows = _rows()\n            row = next((m for m in rows if isinstance(m, dict) and m.get(\"slug\") == slug), None)\n            if row is None:\n",
        "after": "    try:\n        rows = _rows()\n        with _pub._OnlyOne():\n            row = next((m for m in rows if isinstance(m, dict) and m.get(\"slug\") == slug), None)\n            if row is None:\n",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★通称・タイプ：作り直しの例外で機種行を戻さない（Codex指摘）★",
        "file": "scripts/machine_meta.py",
        "before": "        ok = False\n        _log(f\"{slug}: 作り直しで例外: {type(e).__name__}: {e}\")\n",
        "after": "        raise\n",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★Xの投稿待ち：投稿中に足された告知を古い一覧で上書きする（Codex指摘）★",
        "file": "scripts/x_post_queue.py",
        "before": "        res = update(_apply, path)\n",
        "after": "        res = _apply(d)\n        _save(d, path or QUEUE)\n",
        "run": ["scripts/x_post_queue.py"],
    },
    {
        "why": "★Xの投稿待ち：あきらめた告知を控えに残さない（誰にも知らされず消える・Codex指摘）★",
        "file": "scripts/x_post_queue.py",
        "before": "    if recent:\n",
        "after": "    if False:\n",
        "run": ["scripts/x_post_queue.py"],
    },
    {
        "why": "★育成：題名が中身と食い違っていても見送る（Codex指摘）★",
        "file": "scripts/grow_machine.py",
        "before": "    return (t != full) if shown else (t == full)\n",
        "after": "    return False\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★モードの記録：古い記録の済んだ日を引き継がない（見直しが停滞を隠す・Codex指摘）★",
        "file": "scripts/mode_queue.py",
        "before": "        first = str((prev or {}).get(\"at\") or \"\")[:10]\n",
        "after": "        pass\n",
        "run": ["scripts/mode_queue.py"],
    },
    {
        "why": "★Xの投稿待ち：書き込みロックを取らない（同時に足すと消える・Codex再指摘）★",
        "file": "scripts/x_post_queue.py",
        "before": "        self._g = _tl._Guard(path + \".write\", timeout=timeout)\n",
        "after": "        self._g = _tl._Guard(path + \".write\" + str(id(self)), timeout=timeout)\n",
        "run": ["scripts/x_post_queue.py"],
    },
    {
        "why": "★Xの投稿待ち：run どうしの排他を外す（同じ告知を二重に投稿する・Codex再々指摘）★",
        "file": "scripts/x_post_queue.py",
        "before": "        self._g = _tl._Guard(LOCK, timeout=timeout)\n",
        "after": "        self._g = _tl._Guard(LOCK + str(id(self)), timeout=timeout)\n",
        "run": ["scripts/x_post_queue.py"],
    },
    {
        "why": "★直しの記録：封のあとの記録を取り下げられない（点検済みの印が毎回断られる・Codex3回目）★",
        "file": "scripts/repair_journal.py",
        "before": "WITHDRAWABLE = (\"DETECTED\", \"CLAUDE_SEALED\", \"CODEX_RECEIVED\", \"AGREED\")\n",
        "after": "WITHDRAWABLE = (\"AGREED\",)\n",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★直しの記録：昔の記録のコミット番号が確かめられないと閉じられない（Codex3回目）★",
        "file": "scripts/repair_journal.py",
        "before": "            if check == \"none\":\n                raise JournalError(f\"直しが公開用の枝に入っていることを確かめられません: {why_c}\")\n            commit_unverified = why_c\n",
        "after": "            raise JournalError(f\"直しが公開用の枝に入っていることを確かめられません: {why_c}\")\n            commit_unverified = why_c\n",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★固定ページ：読み終われなかったページを後ろへ回さない（巡回が止まる・Codex3回目）★",
        "file": "scripts/fix_static_text.py",
        "before": "    pool = [pg for pg in ROTATION if not _held(pg)] or list(ROTATION)\n",
        "after": "    pool = list(ROTATION)\n",
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★固定ページ：巡回が止まっても見張り番に知らせない★",
        "file": "scripts/fix_static_text.py",
        "before": "    if not last or last < stall_cut:\n",
        "after": "    if False:\n",
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★期待値ランキング：一度も着手していなくても知らせない（Codex3回目）★",
        "file": "scripts/reset_ev.py",
        "before": "    if not base and tg:\n",
        "after": "    if False:\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★記事を直す道具：土台を直しても根拠3欄を戻さない（Codex3回目）★",
        "file": "scripts/decide_now.py",
        "before": "        _rev = _dsx.revert_if_basis_changed(_before_write, d, _dsx._row(slug))\n",
        "after": "        _rev = []\n",
        "run": ["scripts/derived_sections.py"],
    },
    {
        "why": "★担当機種：1項目でも残っていても仕上がった扱いにする★",
        "file": "scripts/machine_turn.py",
        "before": "            if (tr.get(\"items\") or {}).get(k, {}).get(\"result\") in (None, \"LATER\")\n",
        "after": "            if False\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★担当機種：当日に始めた担当まで見張り番が知らせる（朝のタスクの最中に誤報）★",
        "file": "scripts/machine_turn.py",
        "before": "        if tr[\"started\"] < today:\n",
        "after": "        if tr[\"started\"] <= today:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★担当機種：始めた日が古くそろい済みの点検表へ書き足せる（kabaneri の🟡が毎朝続いた形）★",
        "file": "scripts/machine_turn.py",
        "before": "    if str(tr.get(\"started\") or \"\") < _lo and not missing(slug, tr, rows):\n",
        "after": "    if False:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★担当機種：そろっていない古い点検表まで書き足しを断る（前の日の担当を仕上げられない）★",
        "file": "scripts/machine_turn.py",
        "before": "    if str(tr.get(\"started\") or \"\") < _lo and not missing(slug, tr, rows):\n",
        "after": "    if str(tr.get(\"started\") or \"\") < _lo:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★担当機種：LATER・NA に理由を求めない★",
        "file": "scripts/machine_turn.py",
        "before": "    if result in NEED_NOTE and len(str(note or \"\").strip()) < 10:\n",
        "after": "    if False:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★担当機種：昔の機種と新台で項目を分けない★",
        "file": "scripts/machine_turn.py",
        "before": "    out += list(AUTO_ITEMS if _pd.is_auto(row or {}) else LEGACY_ITEMS)\n",
        "after": "    out += list(LEGACY_ITEMS)\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★大手との差：確定値にも記事にも無い数字を足せる★",
        "file": "scripts/add_items.py",
        "before": "            if nu in pairs or (nu[1] == \"\" and nu[0] in toks) or nu[0] in rec_toks or _canon(nu[0]) in rec_toks:\n",
        "after": "            if True:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：新台にも行・1文を足せる（育成が消す）★",
        "file": "scripts/add_items.py",
        "before": "        if auto and a[\"op\"] != \"add_section\":\n",
        "after": "        if False:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：記事に在る欄の名前でも足す★",
        "file": "scripts/add_items.py",
        "before": "        if title in titles:\n",
        "after": "        if False:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：ページを作り直せなくても記事を戻さない★",
        "file": "scripts/add_items.py",
        "before": "    if not ok:\n        if io.open(p, encoding=\"utf-8\", newline=\"\").read() == new_raw:\n",
        "after": "    if False:\n        if io.open(p, encoding=\"utf-8\", newline=\"\").read() == new_raw:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★新台の欄の並び：足した欄を数えない（足した新台が関所で止まる）★",
        "file": "scripts/build_new_article.py",
        "before": "    want = want + [x for x in titles if x in _added and x not in want]\n",
        "after": "    pass\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★育成：大手と比べて足した欄を持ち越さない（翌朝消える）★",
        "file": "scripts/grow_machine.py",
        "before": "        secs.insert(pos, json.loads(json.dumps(prev)))\n        out.append(prev[\"title\"])\n",
        "after": "        out.append(prev[\"title\"])\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★ポチポチくん：担当の回でも間隔どおりにしか見ない★",
        "file": "scripts/pochipochi.py",
        "before": "    if turn:\n        return rec[\"checked\"] != today.isoformat()\n",
        "after": "",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★ポチポチくん：担当の回でも小役の確かめ直しを間隔どおりにする★",
        "file": "scripts/pochipochi.py",
        "before": "    if turn and rec[\"checked\"] != (today or datetime.date.today()).isoformat():\n",
        "after": "    if False:\n",
        "run": ["scripts/pochipochi.py"],
    },
    {
        "why": "★昔の機種の導入日：担当の回でも30日以内は取り直さない★",
        "file": "scripts/legacy_release.py",
        "before": "            if only is None and rec.get(\"url\") == u",
        "after": "            if rec.get(\"url\") == u",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★設置店舗数：担当の回でも全部の候補を取り直す★",
        "file": "scripts/hall_presence.py",
        "before": "    if only is not None:\n        cands = [s for s in cands if s in only]\n",
        "after": "",
        "run": ["scripts/hall_presence.py"],
    },
    {
        "why": "★直しの記録：合意前に取り下げた記録を壊れた記録にする（Codex）★",
        "file": "scripts/repair_journal.py",
        "before": "        _from = rec.get(\"withdrawn_from\") or \"AGREED\"\n",
        "after": "        _from = \"AGREED\"\n",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★大手との差：欄の見出しの数字を確かめない（Codex）★",
        "file": "scripts/add_items.py",
        "before": "            texts.append(title if isinstance(title, str) else \"\")   # ★見出しの数字も作らない★（Codexの指摘）\n",
        "after": "",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：確定値の覚え書きの数字まで使う（Codex）★",
        "file": "scripts/add_items.py",
        "before": "    return [str(x) for x in _cv.check_shape(field, value)]\n",
        "after": "    return [json.dumps(value, ensure_ascii=False)]\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：確定値の数と単位を組み立てない（777G が使えない・Codex）★",
        "file": "scripts/add_items.py",
        "before": "            for tok, _unit in _dn.numbers_with_unit(st):\n                toks.add(tok)\n                toks.add(_canon(tok))          # ★31.0 と 31 は同じ数★（Codexの指摘）\n",
        "after": "            pass\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★担当機種：古い担当は見張り番から外す（Codex）★",
        "file": "scripts/machine_turn.py",
        "before": "        if tr[\"started\"] < today:\n",
        "after": "        if tr[\"started\"] < today and tr[\"started\"] >= \"2026-11-29\":\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★固定ページ：一度も読み終えていないページの停滞を見ない（Codex）★",
        "file": "scripts/fix_static_text.py",
        "before": "    old += [pg for pg in ROTATION if not seen.get(pg) and (first.get(pg) or \"9999\") <= cut]\n",
        "after": "",
        "run": ["scripts/fix_static_text.py"],
    },
    {
        "why": "★大手との差：31.0 と 31 を別の数として扱う（Codex）★",
        "file": "scripts/add_items.py",
        "before": "                toks.add(_canon(tok))          # ★31.0 と 31 は同じ数★（Codexの指摘）\n",
        "after": "",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定別でない項目の数字の鍵も設定の番号として使う（Codex）★",
        "file": "scripts/add_items.py",
        "before": "        if str((_sp.FIELDS.get(_cv.base_field(f)) or {}).get(\"kind\") or \"\").startswith(\"per_setting\")",
        "after": "        if True",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★push前の関所：機種ページの点検を呼ばない（作るコードを直してもページが古いまま）★",
        "file": "scripts/pre_push_check.py",
        "before": "    _pg_ng = pages_check_problem(changed, _hub_run)\n",
        "after": "    _pg_ng = \"\"\n",
        "run": ["scripts/pre_push_check.py"],
    },
    {
        "why": "★育成：噂の欄を持ち越さない（翌朝消える）★",
        "file": "scripts/grow_machine.py",
        "before": "    secs.append(json.loads(json.dumps(prev)))\n    return True\n",
        "after": "    return True\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★担当機種：人気を見終わった印と点検表を突き合わせない★",
        "file": "scripts/machine_turn.py",
        "before": "        if not tr or not _turn_covers_week(tr, week):\n",
        "after": "        if False:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★大手との差：基本情報表に同じ項目の行を重ねる★",
        "file": "scripts/add_items.py",
        "before": "            if (_same and not _mine) or rw[0] in fix_facts \\\n",
        "after": "            if False and (_same and not _mine) or rw[0] in fix_facts \\\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：新台の基本情報表にも足せる（育成が消す）★",
        "file": "scripts/add_items.py",
        "before": "            if auto:\n                p.append(f\"{w}: 基本情報表に足せるのは昔の機種だけです（新台は育成が作り直す）\")\n",
        "after": "            if False:\n                p.append(f\"{w}: 基本情報表に足せるのは昔の機種だけです（新台は育成が作り直す）\")\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：基本情報表の数字を確かめない★",
        "file": "scripts/add_items.py",
        "before": "            made = _numbers_ok([x for x in rw if isinstance(x, str)], _pool_f, rec_toks,\n                               item_strings(a.get(\"fields\") or [], confirmed))\n",
        "after": "            made = []\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★育成：足した欄の数字が古くなっても持ち越す★",
        "file": "scripts/grow_machine.py",
        "before": "        if not _added_numbers_ok(prev, detail, row or {}, slug, confirmed, gone):\n",
        "after": "        if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★最終更新日：ポチポチくんの変化を数えない★",
        "file": "scripts/updated_dates.py",
        "before": "        got = [x for x in (rows.get(s), dets.get(s), pochi.get(s)) if x]\n",
        "after": "        got = [x for x in (rows.get(s), dets.get(s)) if x]\n",
        "run": ["scripts/updated_dates.py"],
    },
    {
        "why": "★直しの記録：止まったままの記録を挙げない★",
        "file": "scripts/repair_journal.py",
        "before": "        if age >= days:\n",
        "after": "        if False:\n",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★運営者への質問：答えが無いまま7日たっても挙げない★",
        "file": "scripts/owner_questions.py",
        "before": "            if now_d - _dt_of(it[\"sent_at\"]) >= _dt.timedelta(days=days):\n",
        "after": "            if False:\n",
        "run": ["scripts/owner_questions.py"],
    },
    {
        "why": "★運営者への質問：取り下げに2AIの両方を求めない★",
        "file": "scripts/owner_questions.py",
        "before": "    if _cv.judges_pair([x.strip() for x in (by or []) if str(x).strip()]) is None:\n",
        "after": "    if False:\n",
        "run": ["scripts/owner_questions.py"],
    },
    {
        "why": "★メーカー欄の控え：使わないの控えはページが変わっても効く★",
        "file": "scripts/maker_identity_cache.py",
        "before": "                    and str(rec.get(\"body_sha256\")) != _page_sha(runtime_page):\n",
        "after": "                    and False:\n",
        "run": ["scripts/maker_identity_cache.py"],
    },
    {
        "why": "★昔の機種の導入日：写すのに2AIの両方を求めない★",
        "file": "scripts/legacy_release.py",
        "before": "    if _cv.judges_pair([x for x in (by or []) if str(x).strip()]) is None:\n",
        "after": "    if False:\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：古い控えの導入日でも写す★",
        "file": "scripts/legacy_release.py",
        "before": "    elif (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(chk)).days > APPLY_FRESH_DAYS:\n",
        "after": "    elif False:\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：作り直せなくても機種一覧を戻さない★",
        "file": "scripts/legacy_release.py",
        "before": "    if not ok:\n        with _pub._OnlyOne():\n",
        "after": "    if False:\n        with _pub._OnlyOne():\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：機種一覧とDMMの食い違いを挙げない★",
        "file": "scripts/legacy_release.py",
        "before": "        if mine[:n] != dmm[:n]:\n",
        "after": "        if False:\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★通称・タイプ：空の新台が進んでいなくても知らせない★",
        "file": "scripts/machine_meta.py",
        "before": "    if days >= STALL_DAYS:\n",
        "after": "    if False:\n",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★運営者への質問：取り下げた質問を同じ題で使い回す（二度と届かない・Codex）★",
        "file": "scripts/owner_questions.py",
        "before": "        if it.get(\"title\") == title and not _closed(it):\n",
        "after": "        if it.get(\"title\") == title and not it.get(\"answered_at\"):\n",
        "run": ["scripts/owner_questions.py"],
    },
    {
        "why": "★昔の機種の導入日：いまの結び付けと控えのURLを照合しない（別機種の日付・Codex）★",
        "file": "scripts/legacy_release.py",
        "before": "        if not _bu or _bu != rec.get(\"url\"):\n",
        "after": "        if False:\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★大手との差：同じ決定の中の同じ項目の行を見ない（Codex）★",
        "file": "scripts/add_items.py",
        "before": "                    or any(isinstance(x, list) and x and x[0] == rw[0] for x in new_facts):\n",
        "after": "                    or False:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★最終更新日：ポチポチくんから外した日を数えない（Codex）★",
        "file": "scripts/updated_dates.py",
        "before": "            if prev.get(s) != cur.get(s):          # ★外した日も変化として数える★（Codexの指摘）\n",
        "after": "            if prev.get(s) != cur.get(s) and s in cur:\n",
        "run": ["scripts/updated_dates.py"],
    },
    {
        "why": "★育成：持ち越さなかった足した欄の免除が基本情報表・要約にも及ぶ（Codex）★",
        "file": "scripts/grow_machine.py",
        "before": "    return [u for u in units if not (u[0] in (\"body\", \"table\", \"note\") and len(u) >= 2 and u[1] in gone)]\n",
        "after": "    return [u for u in units if not (len(u) >= 2 and u[1] in gone)]\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★運営者への質問：壊れた日時を先頭19字に切って読む（読めない日時が答え待ちから消える・Codex）★",
        "file": "scripts/owner_questions.py",
        "before": "        if not _re.fullmatch(r\"\\d{4}-\\d{2}-\\d{2}[ T]\\d{2}:\\d{2}:\\d{2}\", t):\n",
        "after": "        t = t[:19]\n        if False:\n",
        "run": ["scripts/owner_questions.py"],
    },
    {
        "why": "★担当機種：締切の45分前より前でも LATER（見込みで翌日へ回せる・11/11に9:36で終えた）★",
        "file": "scripts/machine_turn.py",
        "before": "        if _early:\n            raise TurnError(f\"★締切（{_dl}）の{LATER_WINDOW_MIN}分前",
        "after": "        if False:\n            raise TurnError(f\"★締切（{_dl}）の{LATER_WINDOW_MIN}分前",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★担当機種：そろっていない担当が残っていても、締切前に「終わってよい」と答える★",
        "file": "scripts/machine_turn.py",
        "before": "        if miss:\n            left.append(",
        "after": "        if False:\n            left.append(",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★担当機種：Codexの利用制限を理由に天井以外も締切前に翌日へ回せる★",
        "file": "scripts/machine_turn.py",
        "before": "    if codex_limited and not (result == \"LATER\" and item == \"ceiling\"):\n",
        "after": "    if False:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★担当機種：利用制限で今日回した天井まで「終わってはいけない」に数える（その日はもう決められない）★",
        "file": "scripts/machine_turn.py",
        "before": "                if not (its.get(k, {}).get(\"codex_limited\") and its.get(k, {}).get(\"at\") == today)]\n",
        "after": "                if True]\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★運営者への質問：同じ本文で出し直すたびに送った印を消す（同じ質問が3回届いた）★",
        "file": "scripts/owner_questions.py",
        "before": "            if it.get(\"detail\") == detail and it.get(\"sent_at\"):\n",
        "after": "            if False:\n",
        "run": ["scripts/owner_questions.py"],
    },
    {
        "why": "★運営者への質問：機械が閉じた質問も届け直し・答え待ちに出す★",
        "file": "scripts/owner_questions.py",
        "before": "    return bool(it.get(\"answered_at\") or it.get(\"retracted_at\") or it.get(\"resolved_at\"))\n",
        "after": "    return bool(it.get(\"answered_at\") or it.get(\"retracted_at\"))\n",
        "run": ["scripts/owner_questions.py"],
    },
    {
        "why": "★運営者への質問：送り済みの質問を「閉じていない質問」に出さない（2AIで片づいても閉じ忘れる・12/25）★",
        "file": "scripts/owner_questions.py",
        "before": "    return [it for it in _load(path)[\"items\"] if not _closed(it)]\n",
        "after": "    return [it for it in _load(path)[\"items\"] if not _closed(it) and not it.get(\"sent_at\")]\n",
        "run": ["scripts/owner_questions.py"],
    },
    {
        "why": "★運営者への質問：本文を変えて出し直しても、聞いた日時を古いまま出す（前の結論で閉じてしまう・Codex）★",
        "file": "scripts/owner_questions.py",
        "before": "            if it.get(\"detail\") != detail:\n",
        "after": "            if False:\n",
        "run": ["scripts/owner_questions.py"],
    },
    {
        "why": "★運営者への質問：題の違う質問まで閉じる★",
        "file": "scripts/owner_questions.py",
        "before": "    hits = [it for it in d[\"items\"] if it.get(\"title\") == title and not _closed(it)]\n",
        "after": "    hits = [it for it in d[\"items\"] if title[:4] in str(it.get(\"title\")) and not _closed(it)]\n",
        "run": ["scripts/owner_questions.py"],
    },
    {
        "why": "★育成：書けても、運営者へ回した『育てる処理を止めています』の質問を閉じない（古い質問がメールされ続けた）★",
        "file": "scripts/grow_machine.py",
        "before": "        _close_stuck_questions(a.slug)       # ★書けた★\n",
        "after": "        pass\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：読み比べて足すものが無い（内容は再現できている）のに質問を閉じない★",
        "file": "scripts/grow_machine.py",
        "before": "            _close_stuck_questions(a.slug)   # ★読み比べて足すものが無い＝内容は再現できている★\n",
        "after": "            pass\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：下見の段（書き込み前）で質問を閉じる（その後失敗しても閉じたまま・Codex）★",
        "file": "scripts/grow_machine.py",
        "before": "    if ok:\n        _stuck_clear(slug)\n",
        "after": "    if ok:\n        _stuck_clear(slug)\n        _close_stuck_questions(slug)\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：通ったとき、ほかの機種の質問まで閉じる★",
        "file": "scripts/grow_machine.py",
        "before": "            _ids = _oq.close_resolved(_oq.STORE, f\"{slug}: {_title}\",",
        "after": "            _ids = _oq.close_resolved(_oq.STORE, f\"zzz_other: {_title}\",",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：確定値が変わっても、全欄が埋まった新台は育てない（訂正が届かない・Codex5回目）★",
        "file": "scripts/grow_machine.py",
        "before": "            if confirmed_drift(str(m.get(\"slug\") or \"\")):\n                return \"\"\n",
        "after": "            if False:\n                return \"\"\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：足した欄の確定値由来の数字を、今の確定値と照らさない（Codex5回目）★",
        "file": "scripts/grow_machine.py",
        "before": "            if src == \"fields\":\n",
        "after": "            if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★大手との差：足した数字の出どころを控えない★",
        "file": "scripts/add_items.py",
        "before": "                a[\"_number_sources\"] = sorted({\n",
        "after": "                a[\"_number_sources_x\"] = sorted({\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：前に足した欄を同じ名前で直せない（Codex5回目）★",
        "file": "scripts/add_items.py",
        "before": "                    _replace = title in _added_all\n",
        "after": "                    _replace = False\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★昔の機種の導入日：写したことを控えない★",
        "file": "scripts/legacy_release.py",
        "before": "    d.setdefault(\"applied\", {})[slug] = rel\n",
        "after": "",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：結び付けを取り消しても写した導入日を見ない（Codex5回目）★",
        "file": "scripts/legacy_release.py",
        "before": "        if s9 in applied and s9 not in (d.get(\"machines\") or {}) \\\n",
        "after": "        if False and s9 not in (d.get(\"machines\") or {}) \\\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★担当機種：点検済みの印と点検表を突き合わせない（Codex5回目）★",
        "file": "scripts/machine_turn.py",
        "before": "        if not tr or tr[\"started\"] < lo or (tr[\"started\"] < day and _stale_turn(tr, day)):\n",
        "after": "        if False:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★育成：確定値が変わり記事も変わったのに、件数が増えないと書かない（値の訂正が届かない・代役）★",
        "file": "scripts/grow_machine.py",
        "before": "    if nn and cv_changed and content_changed(old_detail, new_detail):\n",
        "after": "    if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：足した欄の設定の番号を、足したときと同じ数え方で照らさない（代役）★",
        "file": "scripts/grow_machine.py",
        "before": "        rec |= set(frec)\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★大手との差：確定値に在る数字を、記事にもあれば「記事から」と控える（代役）★",
        "file": "scripts/add_items.py",
        "before": "                    f\"{nu[0]}{nu[1]}|\" + (\"fields\" if (nu[0] in rec_toks or _canon(nu[0]) in rec_toks)\n",
        "after": "                    f\"{nu[0]}{nu[1]}|\" + (\"fields\" if False\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：置き換えるとき古い欄の数字を「記事にある」に数える（代役）★",
        "file": "scripts/add_items.py",
        "before": "                    pool = number_pool(dict(detail, sections=[\n",
        "after": "                    pool = base_pool or number_pool(dict(detail, sections=[\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：作り直せずに戻しても、控えの記録を残す（代役）★",
        "file": "scripts/add_items.py",
        "before": "            _write_atomic(BASIS, json.dumps([x for x in _b2 if x != _entry], ensure_ascii=False, indent=1) + \"\\n\")\n",
        "after": "            _write_atomic(BASIS, json.dumps([x for x in _b2], ensure_ascii=False, indent=1) + \"\\n\")\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★昔の機種の導入日：結び付けが読めないと控えを全部捨てる（代役）★",
        "file": "scripts/legacy_release.py",
        "before": "            raise LegacyReleaseError(f\"結び付けを読めないので、控えを確かめられません（{s}: {type(e).__name__}）\")\n",
        "after": "            u = None\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：基本情報表へ足した導入日の取り残しを見ない（代役）★",
        "file": "scripts/legacy_release.py",
        "before": "        live = [r for r in rows9 if r in ft]\n",
        "after": "        live = []\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：2AIが「このままでよい」と決めても取り残しの知らせが消えない（代役）★",
        "file": "scripts/legacy_release.py",
        "before": "        (d.get(\"applied\") or {}).pop(slug, None)\n    # ★控えの導入日も残す★",
        "after": "        pass\n    # ★控えの導入日も残す★",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：「このままでよい」の印を基本情報表の取り残しで見ない（代役）★",
        "file": "scripts/legacy_release.py",
        "before": "        if s9 in kept and str(b.get(\"at\") or \"\") <= str((kept[s9] or {}).get(\"at\") or \"\") \\\n",
        "after": "        if False and str(b.get(\"at\") or \"\") <= str((kept[s9] or {}).get(\"at\") or \"\") \\\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★担当機種：後で始めた点検表があるのに、前の点検済みの印を「無い」と挙げる（代役）★",
        "file": "scripts/machine_turn.py",
        "before": "        if not tr or tr[\"started\"] < lo or (tr[\"started\"] < day and _stale_turn(tr, day)):\n",
        "after": "        if not tr or tr[\"started\"] > day or tr[\"started\"] < lo or (tr[\"started\"] < day and _stale_turn(tr, day)):\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★担当機種：ずっと前の点検表で、その後の点検済みの印を覆う（代役）★",
        "file": "scripts/machine_turn.py",
        "before": "        if not tr or tr[\"started\"] < lo or (tr[\"started\"] < day and _stale_turn(tr, day)):\n",
        "after": "        if not tr or (tr[\"started\"] < day and _stale_turn(tr, day)):\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★昔の機種の導入日：1件の結び付けが使えないだけで全機種の取り直しを止める（代役6回目）★",
        "file": "scripts/legacy_release.py",
        "before": "        except _lb.BindingError:\n            # ★★この1件の結び付けが使えない",
        "after": "        except ZeroDivisionError:\n            # ★★この1件の結び付けが使えない",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：基本情報表の日付が控えと食い違っても挙げない（代役6回目）★",
        "file": "scripts/legacy_release.py",
        "before": "                                         have[s9].get(\"release\")) for r in live):\n",
        "after": "                                         have[s9].get(\"release\")) or True for r in live):\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：「このままでよい」の印が、後で足し直した行まで黙らせる（代役6回目）★",
        "file": "scripts/legacy_release.py",
        "before": "        if s9 in kept and str(b.get(\"at\") or \"\") <= str((kept[s9] or {}).get(\"at\") or \"\") \\\n",
        "after": "        if s9 in kept and True \\\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★大手との差：置き換えるとき、ほかの足した欄の古い数字を「記事にある」に数える（代役6回目）★",
        "file": "scripts/add_items.py",
        "before": "                        if not (isinstance(s, dict) and s.get(\"title\") in (_added_all | {title}))]),\n",
        "after": "                        if not (isinstance(s, dict) and s.get(\"title\") in {title})]),\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★担当機種：最後の点検から60日を超えた機種を見張らない（代役6回目）★",
        "file": "scripts/machine_turn.py",
        "before": "        if (last and last < lim) or (not last and (\"publication_policy\" not in m or bool(_rel))):\n",
        "after": "        if False:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★担当機種：新台期間の機種まで点検の古さに数える（代役6回目）★",
        "file": "scripts/machine_turn.py",
        "before": "        if \"publication_policy\" in m and (_gm.is_new_machine(m.get(\"release_date\"), _dt.date.fromisoformat(today))\n",
        "after": "        if \"publication_policy\" in m and (False\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★昔の機種の導入日：待ち行列が読めない日に、控えの導入日を全部捨てる（代役7回目）★",
        "file": "scripts/legacy_release.py",
        "before": "            _pmq.load()\n",
        "after": "            pass\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：結び付けの控えが無いのに、導入日の控えを全部捨てる（代役7回目）★",
        "file": "scripts/legacy_release.py",
        "before": "            if d[\"machines\"] and not os.path.isfile(_lb.STORE):\n",
        "after": "            if False:\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：「このままでよい」が、控えの導入日が変わった後も効く（代役7回目）★",
        "file": "scripts/legacy_release.py",
        "before": "                and str((kept[s9] or {}).get(\"release\") or \"\") == str((have.get(s9) or {}).get(\"release\") or \"\"):\n",
        "after": "                and True:\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：月までの書き方を、日まである値と食い違い扱いにする（代役7回目）★",
        "file": "scripts/legacy_release.py",
        "before": "    return x[:n] == y[:n]\n",
        "after": "    return x == y\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★大手との差：この道具で足した基本情報表の行を直せない（代役7回目）★",
        "file": "scripts/add_items.py",
        "before": "                if _mine:\n                    fix_facts[rw[0]] = list(rw)\n",
        "after": "                if False:\n                    fix_facts[rw[0]] = list(rw)\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：基本情報表の行を直すとき、古い行の数字を「記事にある」に数える（代役7回目）★",
        "file": "scripts/add_items.py",
        "before": "                if _mine else base_pool\n",
        "after": "                if False else base_pool\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★担当機種：導入前の新台まで点検の古さに数える（代役7回目）★",
        "file": "scripts/machine_turn.py",
        "before": "                                          or str(m.get(\"release_date\") or \"\")[:len(today)] > today):\n",
        "after": "                                          or False):\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★記事を直す：表の小見出しを名指ししても、注記として扱う（代役7回目）★",
        "file": "scripts/decide_now.py",
        "before": "                        plan.append((\"table_label\", si, ti, a))\n",
        "after": "                        plan.append((\"table_note\", si, ti, a))\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★記事を直す：表の小見出しを書くとき何もしない（代役7回目）★",
        "file": "scripts/decide_now.py",
        "before": "                sec[\"tables\"][bi][\"label\"] = a[\"after\"]\n",
        "after": "                pass\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★人気順：取り直せない日が続いても見張らない（代役7回目）★",
        "file": "scripts/popular_machines.py",
        "before": "    if days > STALE_RANK_DAYS:\n",
        "after": "    if False:\n",
        "run": ["scripts/popular_machines.py"],
    },
    {
        "why": "★昔の機種の導入日：取り直しの途中で待ち行列が読めなくなると、残りの控えを捨てる（代役8回目）★",
        "file": "scripts/legacy_release.py",
        "before": "                    _pmr.load()\n",
        "after": "                    pass\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：記録がある機種の「このままでよい」で、写した印まで消す（代役8回目）★",
        "file": "scripts/legacy_release.py",
        "before": "    if slug not in (d.get(\"machines\") or {}):\n        (d.get(\"applied\") or {}).pop(slug, None)\n",
        "after": "    if True:\n        (d.get(\"applied\") or {}).pop(slug, None)\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★チェッカー：50枚あたりG数を、記事・確定値に無い数でも書く（代役8回目）★",
        "file": "scripts/checker_verdict.py",
        "before": "        ng += coin_basis_problems(slug, dec)\n",
        "after": "        pass\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★チェッカー：新台の50枚あたりG数まで決定で書く（代役8回目）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if \"publication_policy\" in m:\n        ng.append(f\"{slug}: 新台の50枚あたりG数は育成が材料から作ります\")\n",
        "after": "    if False:\n        ng.append(f\"{slug}: 新台の50枚あたりG数は育成が材料から作ります\")\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★通信の名簿：規約の確認期限が近づいても知らせない（代役8回目）★",
        "file": "scripts/automation_policy.py",
        "before": "        if c.get(\"status\") == APPROVED and rb and rb <= lim:\n",
        "after": "        if False:\n",
        "run": ["scripts/automation_policy.py"],
    },
    {
        "why": "★チェッカー：50枚あたりG数の逐語が記事に無くても書く（代役9回目）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if not any(_at_boundary(s9) for s9 in _article_strings(slug)):\n",
        "after": "    if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★昔の機種の導入日：待ち行列が読めない種類の例外を、1件の不具合として捨てる（代役9回目）★",
        "file": "scripts/legacy_release.py",
        "before": "        except _lb.PendingUnreadable as e:\n",
        "after": "        except ZeroDivisionError as e:\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★新台の見張り：機種ページが未定でもカレンダーに日付がある新台を、導入3日前に知らせない（代役9回目）★",
        "file": "scripts/add_machine_health.py",
        "before": "            if len(rel) == 10 and _fresh and _td <= rel and not far_from_release(rel, today):\n",
        "after": "            if False:\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★チェッカー：50枚あたりG数の逐語を、数の途中から切っても通す（代役10回目）★",
        "file": "scripts/checker_verdict.py",
        "before": "            if i0 == 0 or not (s9[i0 - 1].isdigit() or s9[i0 - 1] in \".,，．\"):\n",
        "after": "            if True:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★チェッカー：50枚あたりG数の逐語に「50枚」「コイン持ち」などが無くても通す（代役10回目）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if not coin_near(q, v):\n",
        "after": "    if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★新台の見張り：未定の新台の🔴を、導入日を過ぎても・古い日付でも出し続ける（代役10回目）★",
        "file": "scripts/add_machine_health.py",
        "before": "            if len(rel) == 10 and _fresh and _td <= rel and not far_from_release(rel, today):\n",
        "after": "            if len(rel) == 10 and not far_from_release(rel, today):\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★待ち行列：導入日を受け取った日を残さない（代役10回目）★",
        "file": "scripts/pending_machines.py",
        "before": "        **({\"release_seen\": _today()} if str(release or \"\").strip() else {}),\n",
        "after": "",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★待ち行列：既にある控えで、導入日を受け取った日を新しくしない（代役11回目）★",
        "file": "scripts/pending_machines.py",
        "before": "            it[\"release_seen\"] = _today()\n",
        "after": "            pass\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★新台の見張り：未定の新台の🔴を、導入日を過ぎても出す（代役11回目）★",
        "file": "scripts/add_machine_health.py",
        "before": "            if len(rel) == 10 and _fresh and _td <= rel and not far_from_release(rel, today):\n",
        "after": "            if len(rel) == 10 and _fresh and not far_from_release(rel, today):\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★新台の見張り：未定の新台の🔴を、古い日付でも出す（代役11回目）★",
        "file": "scripts/add_machine_health.py",
        "before": "            if len(rel) == 10 and _fresh and _td <= rel and not far_from_release(rel, today):\n",
        "after": "            if len(rel) == 10 and _td <= rel and not far_from_release(rel, today):\n",
        "run": ["scripts/add_machine_health.py"],
    },
    {
        "why": "★チェッカー：50枚あたりG数の前後の言葉が、別のG数や区切りをまたいでも通す（Codex612）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if _cut:\n            before = before[_cut[-1].end():]\n",
        "after": "        if False:\n            before = before[_cut[-1].end():]\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★チェッカー：書いた50枚あたりG数が、最後に2AIで書いた値と違っても知らせない（Codex612）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if _ai._canon(str(last.get(\"coinRate\"))) != v:\n",
        "after": "        if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★昔の機種の導入日：取り直しの途中で結び付けの控え全体が壊れても、控えを捨てる（Codex612）★",
        "file": "scripts/legacy_release.py",
        "before": "                    _lb.load()\n                except Exception as e3:",
        "after": "                    pass\n                except Exception as e3:",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★昔の機種の導入日：「このままでよい」を日付だけで比べ、同じ日の後の行まで覆う（Codex612）★",
        "file": "scripts/legacy_release.py",
        "before": "        if s9 in kept and str(b.get(\"at\") or \"\") <= str((kept[s9] or {}).get(\"at\") or \"\") \\\n",
        "after": "        if s9 in kept and str(b.get(\"at\") or \"\")[:10] <= str((kept[s9] or {}).get(\"at\") or \"\") \\\n",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★担当機種：新台期間を過ぎた新台の、点検記録が無いことを見張らない（Codex612）★",
        "file": "scripts/machine_turn.py",
        "before": "        if (last and last < lim) or (not last and (\"publication_policy\" not in m or bool(_rel))):\n",
        "after": "        if (last and last < lim) or (not last and \"publication_policy\" not in m):\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★チェッカー：50枚あたりG数が同じ値なら、根拠の控えを書き直さない（Codex612-2）★",
        "file": "scripts/checker_verdict.py",
        "before": "    _same = new == ms[i]\n",
        "after": "    _same = new == ms[i]\n    if _same:\n        return 0\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★チェッカー：50枚あたりG数で採った確定値が取り消されても知らせない（Codex612-2）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if last.get(\"field\") == \"games_per_50\" and conf is not None and not isinstance(rec, dict):\n",
        "after": "        if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★チェッカー：50枚あたりG数の判断の控えが読めなくても黙る（Codex612-2）★",
        "file": "scripts/checker_verdict.py",
        "before": "        return out + [f\"判断の控え（coin_rate_basis.json）を読めないので照合できません（{type(e).__name__}）\"]\n",
        "after": "        bas = []\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★昔の機種の導入日：結び付けが一瞬だけ読めなかったとき、引き直さずに控えを捨てる（Codex612-2）★",
        "file": "scripts/legacy_release.py",
        "before": "                try:\n                    u = bound(s)\n                except _lb.PendingUnreadable as e4:",
        "after": "                try:\n                    u = None\n                except _lb.PendingUnreadable as e4:",
        "run": ["scripts/legacy_release.py"],
    },
    {
        "why": "★チェッカー：50枚あたりG数の照合で、確定値が読めなかったことを黙る（Codex612-3）★",
        "file": "scripts/checker_verdict.py",
        "before": "        out.append(f\"確定値を読めないので照合できません（{type(e).__name__}）\")\n",
        "after": "        pass\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★昔の機種の題名：設定狙いだけの機種も「天井・狙い目」と名乗る（狙い目の有無を見ない）★",
        "file": "scripts/build_machine_pages.py",
        "before": "    if _td.expected_axes(ck):\n        return LEGACY_ABOUT_FULL\n",
        "after": "    if True:\n        return LEGACY_ABOUT_FULL\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★昔の機種の題名：チェッカーの欄の天井を見ない（天井のある設定狙いの機種が「設定判別・スペック」になる）★",
        "file": "scripts/build_machine_pages.py",
        "before": "            ceil = True\n    if _td.expected_axes(ck):\n",
        "after": "            pass\n    if _td.expected_axes(ck):\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★昔の機種の題名：中身に合わせた名乗りを使わず、全部「天井・狙い目・やめどき」にする★",
        "file": "scripts/build_machine_pages.py",
        "before": "    elif legacy_about(machine) != LEGACY_ABOUT_FULL:\n",
        "after": "    elif False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★昔の機種の題名：チェッカーの無い機種で、天井の有無を見ない★",
        "file": "scripts/build_machine_pages.py",
        "before": "        return \"天井・スペック\" if ceil else \"設定判別・スペック\"\n",
        "after": "        return \"設定判別・スペック\"\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★関連機種：検索に載せない機種（noindex）へもリンクする★",
        "file": "scripts/build_machine_pages.py",
        "before": "            return _pd.machine_class(m) in (\"LEGACY_COMPLETE\", \"AUTO_INDEXABLE\")\n",
        "after": "            return True\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★関連機種：比べる前に箱を伏せない（新台が1件増えるたびに全ページが古い扱い＝夜の公開が止まる）★",
        "file": "scripts/build_machine_pages.py",
        "before": "    return _RELATED_SPAN.sub(RELATED_BEGIN + RELATED_END, text)\n",
        "after": "    return text\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★関連機種：ページの一致検査が箱を伏せずに比べる★",
        "file": "scripts/build_machine_pages.py",
        "before": "        if not out.is_file() or mask_related(out.read_text(encoding=\"utf-8\")) != mask_related(h):\n",
        "after": "        if not out.is_file() or out.read_text(encoding=\"utf-8\") != h:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★未定の新台：機種ページが「未定」のとき、渡されたカレンダーの日付を使わない★",
        "file": "scripts/dmm_machine.py",
        "before": "                cal = _CALENDAR_DAYS.get(said or str(want_id), \"\")\n",
        "after": "                cal = \"\"\n",
        "run": ["scripts/dmm_machine.py"],
    },
    {
        "why": "★未定の新台：カレンダーの日付の形を確かめずに受け取る★（2026-12-20＝形の決まりは release_verdict の1か所へ移った・dmm_machine の確かめは同じ決まりの二重）",
        "file": "scripts/release_verdict.py",
        "before": "    if not _is_day(dec.get(\"day\")):\n",
        "after": "    if False:\n",
        "run": ["scripts/release_verdict.py"],
    },
    {
        "why": "★未定の新台：何日も前にカレンダーで見た古い日付まで使う★",
        "file": "scripts/add_machine_run.py",
        "before": "    if not _pend.calendar_fresh(day, seen, today or _pend._today(), CALENDAR_FRESH_DAYS):\n",
        "after": "    if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★未定の新台：夜のタスクがカレンダーの日付を機種ページを読む前に渡さない★",
        "file": "scripts/add_machine_run.py",
        "before": "    if _dm.use_calendar_day(mid, _cal):\n",
        "after": "    if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★未定の新台：カレンダーで同じ機種が2つの日に出ても、どちらかを使う★",
        "file": "scripts/add_machine_run.py",
        "before": "    if len(hits) != 1:\n",
        "after": "    if not hits:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★未定の新台：読めない月があっても、読めた月だけで日付を決める★",
        "file": "scripts/add_machine_run.py",
        "before": "            _log(f\"  DMMの導入カレンダー {y}年{m}月を読めません（日付を使いません）: {str(e)[:90]}\")\n            return \"\"\n",
        "after": "            _log(f\"  DMMの導入カレンダー {y}年{m}月を読めません（日付を使いません）: {str(e)[:90]}\")\n            continue\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★未定の新台：育成で、見つけたカレンダーの日付を渡さずに確かめ直す★",
        "file": "scripts/grow_machine.py",
        "before": "    if mid and _dm_c.use_calendar_day(mid, cal):\n",
        "after": "    if cal:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★未定の新台：育成で、機種ページが未定でもカレンダーを探さない★",
        "file": "scripts/grow_machine.py",
        "before": "    if not any(_dm_c.RELEASE_UNDECIDED_MARK in str(p) for p in (vo or {}).get(\"problems\") or []):\n        return vo\n",
        "after": "    if True:\n        return vo\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★シリーズ名：記事ページの関連機種が、シリーズ名を見ない★",
        "file": "machine.html",
        "before": "      const sameName = curName && seriesName(x) === curName;\n",
        "after": "      const sameName = false;\n",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★シリーズ名：決定に書いてあっても受け取らない★",
        "file": "scripts/machine_meta.py",
        "before": "    if \"series\" in dec:\n",
        "after": "    if False:\n",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★シリーズ名：判断したときの値と今の機種行が違っても書く★",
        "file": "scripts/machine_meta.py",
        "before": "        if \"before_series\" not in dec or dec.get(\"before_series\") != row.get(\"series\"):\n",
        "after": "        if False:\n",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★シリーズ名：毎朝の育成が持ち越さない（2AIが書いたシリーズ名が翌朝消える）★",
        "file": "scripts/grow_machine.py",
        "before": "    if \"series\" in old_row and \"series\" not in new_row:\n",
        "after": "    if False:\n",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★シリーズ名：作り直せずに戻すとき、無かった鍵を消さない★",
        "file": "scripts/machine_meta.py",
        "before": "                else:\n                    row.pop(\"series\", None)\n",
        "after": "                else:\n                    pass\n",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★シリーズ名：新台の関所が知らない項目として断る★",
        "file": "scripts/publish_new_machine.py",
        "before": "                 \"series\"}\n",
        "after": "                 }\n",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★シリーズ名：通称とタイプが埋まった新台は、シリーズ名が未決でも割り当てない★",
        "file": "scripts/machine_meta.py",
        "before": "             and (not m.get(\"aliases\") or not m.get(\"info\") or \"series\" not in m)]\n    never = ",
        "after": "             and (not m.get(\"aliases\") or not m.get(\"info\"))]\n    never = ",
        "run": ["scripts/machine_meta.py"],
    },
    {
        "why": "★未定の新台：見送りの前の導入日確認で、機種ページが未定ならカレンダーを見ない（カレンダーだけの延期に気づかない・Codex）★",
        "file": "scripts/grow_machine.py",
        "before": "        return _cal_r if _cal_r and _rv_r.calendar_ok(m.group(1), _cal_r) else RELEASE_UNCONFIRMED\n",
        "after": "        return RELEASE_UNCONFIRMED\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★未定の新台：カレンダーで見た日付を専用の欄に残さない（機種ページの日付と区別できない・Codex）★",
        "file": "scripts/pending_machines.py",
        "before": "    item[\"calendar_day\"] = d\n    item[\"calendar_seen\"] = _today()\n    return True\n",
        "after": "    return True\n",
        "run": ["scripts/pending_machines.py"],
    },
    {
        "why": "★未定の新台：カレンダー専用の欄でなく、機種ページの日付（release_seen）でも代用する（Codex）★",
        "file": "scripts/add_machine_run.py",
        "before": "    seen = str(work.get(\"calendar_seen\") or \"\")\n",
        "after": "    seen = str(work.get(\"calendar_seen\") or work.get(\"release_seen\") or \"\")\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★未定の新台：機種ページが未定でカレンダーでも確かめられないとき、空を返して見送りに落とす（Codexの再指摘）★",
        "file": "scripts/grow_machine.py",
        "before": "        return _cal_r if _cal_r and _rv_r.calendar_ok(m.group(1), _cal_r) else RELEASE_UNCONFIRMED\n",
        "after": "        return _cal_r if _cal_r and _rv_r.calendar_ok(m.group(1), _cal_r) else \"\"\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★未定の新台：導入日を確かめられない印を、見送らない理由にしない（Codexの再指摘）★",
        "file": "scripts/grow_machine.py",
        "before": "    if now == RELEASE_UNCONFIRMED:\n        return \"DMMの機種ページが未定で、導入カレンダーでも今の導入日を確かめられません\"\n",
        "after": "    if False:\n        return \"DMMの機種ページが未定で、導入カレンダーでも今の導入日を確かめられません\"\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★未定の新台：機種ページが未定でカレンダーでも確かめられず止まったとき、2AIへ問いを出さない（Codex3回目）★",
        "file": "scripts/grow_machine.py",
        "before": "        out[\"questions\"] += release_undecided_questions(slug, old_release, vo[\"problems\"], vo.get(\"calendar_candidate\"))\n",
        "after": "        pass\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★未定の新台：未定で止まったときの問いを、未定以外の失敗でも出す（Codex3回目）★",
        "file": "scripts/grow_machine.py",
        "before": "    if not any(_dmq.RELEASE_UNDECIDED_MARK in str(x) for x in problems or []):\n        return []\n",
        "after": "    if False:\n        return []\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★止めた欄の作り直し：止めた欄でなくても受け取る（動いている欄を丸ごと置き換えられる）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if key not in stopped:\n        return ng + [f\"「{key}」は止めた欄ではありません",
        "after": "    if False:\n        return ng + [f\"「{key}」は止めた欄ではありません",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：回数の抜けを見ない（行の無い回数が別の回数の線で判定される）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if counts != list(range(first, first + len(counts))):\n",
        "after": "    if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：excellent が無い行を通す（画面の早見表が欠ける）★",
        "file": "scripts/checker_verdict.py",
        "before": "            if need_good and \"excellent\" not in got:\n",
        "after": "            if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：天井を超える線を通す★",
        "file": "scripts/checker_verdict.py",
        "before": "                if limit is not None and v > limit:\n                    ng.append(f\"{where}: {lv}（{v}）が、{why}（{limit}）を超えています\")\n                got[lv] = v",
        "after": "                got[lv] = v",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：注記に作った数字を通す★",
        "file": "scripts/checker_verdict.py",
        "before": "                ng.append(f\"{where}: 注記に、線にも天井にも止めた欄の注記にも無い数字があります: \"",
        "after": "                print(f\"{where}: 注記に、線にも天井にも止めた欄の注記にも無い数字があります: \"",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：書いたあとの交換率の筋を見ない★",
        "file": "scripts/checker_verdict.py",
        "before": "    out = row_view_problems(after, pseudo, m)\n",
        "after": "    out = []\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：公開の関所の答えを見ない★",
        "file": "scripts/checker_verdict.py",
        "before": "                out.append(f\"当てたあと: 公開の関所が止めます（{_txt[:200]}）\")\n",
        "after": "                pass\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：古い回数の線を残す（二軸の契約が止める形のまま）★",
        "file": "scripts/checker_verdict.py",
        "before": "    conf = {kind: rows}\n    if kind == \"suru\":",
        "after": "    conf = dict(_mode_conf(m, key), **{kind: rows})\n    conf.pop(\"_disabled\", None)\n    if kind == \"suru\":",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：足した欄の一覧に残さない（突き合わせの検査が止まる）★",
        "file": "scripts/checker_verdict.py",
        "before": "            _record_adds(slug, [key], dec, had_checker=bool(_had))\n",
        "after": "            pass\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の割り当て：直近7日に試した機種も毎日選ぶ★",
        "file": "scripts/checker_verdict.py",
        "before": "        if last and last > lim:\n            continue\n        got.append((rank.get(s, 10 ** 6), \"\", i, s))",
        "after": "        got.append((rank.get(s, 10 ** 6), \"\", i, s))",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★その他の順番：止まった直しの記録がある機種を先頭にしない★",
        "file": "scripts/popular_machines.py",
        "before": "        got.append((0 if s in stuck_set else 1, last, i, s))",
        "after": "        got.append((1, last, i, s))",
        "run": ["scripts/popular_machines.py"],
    },
    {
        "why": "★その他の順番：新台経路の機種を全部外す（新台期間を過ぎても選ばれない＝直す前の漏れ）★",
        "file": "scripts/popular_machines.py",
        "before": "        if \"publication_policy\" in m and (_gm.is_new_machine(rel or None, today) or rel[:len(iso)] > iso):\n            continue",
        "after": "        if \"publication_policy\" in m:\n            continue",
        "run": ["scripts/popular_machines.py"],
    },
    {
        "why": "★その他の順番：直近10日に点検した機種も選ぶ★",
        "file": "scripts/popular_machines.py",
        "before": "        if last and last >= lim and s not in stuck_set:\n            continue\n        got.append",
        "after": "        got.append",
        "run": ["scripts/popular_machines.py"],
    },
    {
        "why": "★直しの記録の道具：出力を utf-8 にそろえない（cp932 で 🟡 を書いて落ちる）★",
        "file": "scripts/repair_journal.py",
        "before": "            _s.reconfigure(encoding=\"utf-8\", errors=\"replace\")\n",
        "after": "            pass\n",
        "run": ["scripts/repair_journal.py"],
    },
    {
        "why": "★止めた欄の作り直し：止めた欄の上限より手前で終わる表を理由なしで通す（行の書き落としで入力の上限が縮む・Codex review_count_mode_1111 の1）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if _old_max is not None and counts and (kind != \"suru\" or counts[-1] != _old_max) \\\n",
        "after": "    if False and _old_max is not None and counts and (kind != \"suru\" or counts[-1] != _old_max) \\\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：公開の関所の誤りのうち、欄の名前が入ったものしか拾わない（呼び名の重なりを見逃す・Codex review_count_mode_1111 の2）★",
        "file": "scripts/checker_verdict.py",
        "before": "        for _txt in _errs(after):\n            if _txt not in _was:\n",
        "after": "        for _txt in _errs(after):\n            if _txt not in _was and \"checker.\" + key in _txt:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：書けたあとの再実行を断る（文の作り直しで止まった回を先へ進められない・Codex review_count_mode_1111 の3）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if _cur is not None and count_applied(_cur, dec) and not _common_problems(dec, ms)[0]:\n",
        "after": "    if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：スルーの上限を持っていた欄を周期の表にするとき理由を求めない（r2 の1）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if _old_max is not None and counts and (kind != \"suru\" or counts[-1] != _old_max) \\\n",
        "after": "    if _old_max is not None and counts and (kind == \"suru\" and counts[-1] != _old_max) \\\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：当てる前から関所の誤りがある機種でも書く（作り直した欄まで検査されたか分からない・r2 の2）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if _was_err:\n            out.append(\"当てる前から公開の関所の誤りがあります",
        "after": "        if False:\n            out.append(\"当てる前から公開の関所の誤りがあります",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：再実行の判定を一覧の並び全体で比べる（ほかの欄を足すと再開できない・r2 の3）★",
        "file": "scripts/checker_verdict.py",
        "before": "    return _places(want) == _places(m) and _entry(want) == _entry(m) and len(_entry(m)) == 1",
        "after": "    return _places(want) == _places(m) and (want.get(\"checker\") or {}).get(\"modes\") == (m.get(\"checker\") or {}).get(\"modes\")",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：関所がチェッカーごと外しても見ない（r3 の1）★",
        "file": "scripts/checker_verdict.py",
        "before": "                out.append(f\"当てたあと: 公開の関所がチェッカー（{_pth}）を外します（作り直した欄が出ません）\")\n",
        "after": "                pass\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：作り直した欄が公開される欄の一覧に入るかを見ない（r3 の1）★",
        "file": "scripts/checker_verdict.py",
        "before": "        if key not in ((_av_after.get(\"gates\") or {}).get(\"checker_modes\") or []):\n",
        "after": "        if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：再実行の判定で modeData の側しか見ない（直下の食い違いを見逃す・r3 の2）★",
        "file": "scripts/checker_verdict.py",
        "before": "    return _places(want) == _places(m) and _entry(want) == _entry(m) and len(_entry(m)) == 1",
        "after": "    return _mode_conf(want, key) == _mode_conf(m, key) and _entry(want) == _entry(m) and len(_entry(m)) == 1",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：壊れた値（辞書でないもの）どうしの一致を書けている扱いにする（r4）★",
        "file": "scripts/checker_verdict.py",
        "before": "    if not _have or not all(isinstance(x, dict) for x in _have):\n        return False\n",
        "after": "    if not _have:\n        return False\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★止めた欄の作り直し：在るかを値で見る（null を置いていないと取り違える・r5）★",
        "file": "scripts/checker_verdict.py",
        "before": "    _have = [src[key] for src in (_ck_m, _md_m) if key in src]\n",
        "after": "    _have = [src[key] for src in (_ck_m, _md_m) if src.get(key) is not None]\n",
        "run": ["scripts/checker_verdict.py"],
    },
    # ─── 2026-11-13・朝タスクの自己修正（記録し直しで、断られる前に確かめた出典を取り直さない） ───
    {
        "why": "★確定値の記録し直し：断られる前に確かめた出典も取り直す（403で必ず止まる＝なな徹の根拠の差し替えができない・2026-11-13）★",
        "file": "scripts/confirmed_values.py",
        "before": "        if (s.get(\"verified_at\") and _k in _prev\n",
        "after": "        if (False and s.get(\"verified_at\") and _k in _prev\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値の記録し直し：控えに無い出典（書き換えた引用）まで据え置く★",
        "file": "scripts/confirmed_values.py",
        "before": "        if (s.get(\"verified_at\") and _k in _prev\n",
        "after": "        if (s.get(\"verified_at\") and (_k in _prev or _prev.setdefault(_k, s))\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★モードの材料集め：名鑑の一覧で決まらないとき2AIの控えを起点にしない（★炎炎ノ消防隊で何も集めなかった・2026-11-14★）★",
        "file": "scripts/mode_ask.py",
        "before": "    if got:\n        return got\n    import machine_sources as _ms\n",
        "after": "    if True:\n        return got\n    import machine_sources as _ms\n",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★モードの材料集め：隔離された控え（別のページに変わった疑い）まで起点にする★",
        "file": "scripts/mode_ask.py",
        "before": "        if _ms.quarantined(r):\n            continue\n",
        "after": "        if False and _ms.quarantined(r):\n            continue\n",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★モードの材料集め：取得を止めた名鑑（相手に拒否された等）の控えまで起点にする（Codexの指摘2）★",
        "file": "scripts/mode_ask.py",
        "before": "    return str(catalog_of(url).get(\"status\") or \"\") in (\"ACTIVE\", \"SOURCE_ONLY\")\n",
        "after": "    return bool(catalog_of(url))\n",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★モードの材料集め：控えを使う直前の確かめ直しで駄目でも使う（Codexの指摘1）★",
        "file": "scripts/mode_ask.py",
        "before": "        if got.get(\"state\") == ok_state and got.get(\"html\"):\n",
        "after": "        if got.get(\"html\") or True:\n",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★モードの材料集め：一覧で決まっても控えを読みに行く（読めないと止まる・Codexの指摘3）★",
        "file": "scripts/mode_ask.py",
        "before": "    got = [u for u in (directory_urls or []) if catalog_of(u)]\n    if got:\n",
        "after": "    got = [u for u in (directory_urls or []) if catalog_of(u)]\n    _ = control_recs() if callable(control_recs) else None\n    if got:\n",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★モードの材料集め：run が一覧の結果しか見ない（控えへの配線が外れる）★",
        "file": "scripts/mode_ask.py",
        "before": "        return roots_for(slug, name, lambda n: _di.found_urls(_di.find(n)), _controls)\n",
        "after": "        return _di.found_urls(_di.find(name))\n",
        "run": ["scripts/mode_ask.py"],
    },
    # ─── 2026-11-15 設定示唆の札（節の直下の rows）を2AIの決定で直せる ───
    {
        "why": "★設定示唆の札を直す場所を外す（札の誤りを道具で直せず、38記事で残り続ける）★",
        "file": "scripts/decide_now.py",
        "before": "    if where == \"settei\":\n        # ★★設定示唆の札★★",
        "after": "    if where == \"settei_x\":\n        # ★★設定示唆の札★★",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★札へ書き戻す先を間違える（探した札と別のキーへ書く）★",
        "file": "scripts/decide_now.py",
        "before": "        _row[i2] = _put(_row[i2])",
        "after": "        _row[\"trigger\" if i2 == \"hint\" else \"hint\"] = _put(_row[i2])",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★消す節の中の札を同じ決定で直しても通す（直した札が節ごと消えるのに「直した」と報告する）★",
        "file": "scripts/decide_now.py",
        "before": "        if k in (\"settei\", \"settei_in\") and si[0] in _dsec:\n",
        "after": "        if False:\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★担当機種：前の週の終わりに始めて今週仕上げた人気機種の点検表を「始めていない」と数える（dmc5_st で🟡の誤報）★",
        "file": "scripts/machine_turn.py",
        "before": "    return tr[\"started\"] >= lo and any(str(v.get(\"at\") or \"\") >= week\n",
        "after": "    return False and any(str(v.get(\"at\") or \"\") >= week\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★担当機種：ずっと前に始めた点検表でも、今週1項目記録しただけで今週の点検に数える★",
        "file": "scripts/machine_turn.py",
        "before": "    return tr[\"started\"] >= lo and any(str(v.get(\"at\") or \"\") >= week\n",
        "after": "    return any(str(v.get(\"at\") or \"\") >= week\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★大手との差：設定示唆の札に行を足す道を閉じる（札の欄は表が無いので断られる）★",
        "file": "scripts/add_items.py",
        "before": "            elif sec.get(\"type\") == \"settei\" and \"tables\" not in sec:\n",
        "after": "            elif False:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の札に trigger・hint 以外の鍵（強さの印など）を通す★",
        "file": "scripts/add_items.py",
        "before": "                    if not isinstance(r, dict) or set(r) != {\"trigger\", \"hint\"}:\n",
        "after": "                    if not isinstance(r, dict):\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：同じ設定示唆の札を二重に足す★",
        "file": "scripts/add_items.py",
        "before": "                    elif r in (sec.get(\"rows\") or []) or (_cell_txt(r[\"trigger\"]), _cell_txt(r[\"hint\"])) in {\n",
        "after": "                    elif r in (sec.get(\"rows\") or []) or False and {\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の札に漢数字・丸数字を通す（数字の照合をすり抜ける）★",
        "file": "scripts/add_items.py",
        "before": "                        if isinstance(r[k], str) and any(_nm.is_numeral_char(ch) and not (\"0\" <= ch <= \"9\")\n",
        "after": "                        if False and any(_nm.is_numeral_char(ch) and not (\"0\" <= ch <= \"9\")\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：読者に見えない文字だけの設定示唆の札を通す★",
        "file": "scripts/add_items.py",
        "before": "                        if isinstance(r[k], str) and not _bna_v.visible_text(r[k], markdown=False).strip():\n",
        "after": "                        if False:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：札の欄が壊れているとき理由を返さず例外で落ちる★",
        "file": "scripts/add_items.py",
        "before": "                if not isinstance(sec.get(\"rows\"), list):\n                    p.append(f\"{w}: 欄「{sec.get('title')}」の札（rows）が読めません（記事データを確かめてください）\")\n",
        "after": "                if False:\n                    p.append(f\"{w}: 欄「{sec.get('title')}」の札（rows）が読めません（記事データを確かめてください）\")\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：表の鍵（tables）を持つ設定示唆の欄に札を足す（ブラウザには出ない）★",
        "file": "scripts/add_items.py",
        "before": "            elif sec.get(\"type\") == \"settei\" and \"tables\" not in sec:\n",
        "after": "            elif sec.get(\"type\") == \"settei\" and not sec.get(\"tables\"):\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の札に文字参照（&#55 など）を通す（ブラウザで数字に化ける）★",
        "file": "scripts/add_items.py",
        "before": "                        if isinstance(r[k], str) and _html_mod.unescape(r[k]) != r[k]:\n",
        "after": "                        if False:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：配列の形の既存の札と同じ内容を辞書で足して二重に出す★",
        "file": "scripts/add_items.py",
        "before": "                    if (_cell_txt(r[\"trigger\"]), _cell_txt(r[\"hint\"])) in _have:\n",
        "after": "                    if False:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：示唆セルが text と badge の辞書の既存の札を、辞書ごと文字にして比べる（重複を見逃す）★",
        "file": "scripts/add_items.py",
        "before": "                        return re.sub(r\"\\s+\", \" \", str(c.get(\"text\") if isinstance(c, dict) else c)).strip()\n",
        "after": "                        return re.sub(r\"\\s+\", \" \", str(c)).strip()\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の札に桁区切りのカンマ（2,300G）を通す（数字の照合をすり抜ける）★",
        "file": "scripts/add_items.py",
        "before": "                        if isinstance(r[k], str) and re.search(r\"[0-9０-９][,，][0-9０-９]\", r[k]):\n",
        "after": "                        if False:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の札で数字の後ろの空白・全角マイナスを通す（単位や符号を隠せる）★",
        "file": "scripts/add_items.py",
        "before": "                        if isinstance(r[k], str) and (re.search(r\"[0-9０-９]\\s|\\s[0-9０-９]\", r[k])\n",
        "after": "                        if False and (re.search(r\"[0-9０-９]\\s|\\s[0-9０-９]\", r[k])\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：空白の数だけ違う同じ設定示唆の札を二重に出す★",
        "file": "scripts/add_items.py",
        "before": "                        return re.sub(r\"\\s+\", \" \", str(c.get(\"text\") if isinstance(c, dict) else c)).strip()\n",
        "after": "                        return str(c.get(\"text\") if isinstance(c, dict) else c)\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の札に「設定1〜6」以外の数字（分数・小数・符号）を通す★",
        "file": "scripts/add_items.py",
        "before": "                        if isinstance(r[k], str) and any(_nm.is_numeral_char(ch) or ch in _KANJI_DIGITS\n",
        "after": "                        if False and any(_nm.is_numeral_char(ch) or ch in _KANJI_DIGITS\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の札で「設定6%」の形の数字を設定の番号として通す★",
        "file": "scripts/add_items.py",
        "before": "_SETTEI_N = r\"設定[1-6](?=以上|以下|濃厚|否定|示唆|確定|期待|優遇|が|の|を|は|と|・|、|。|）|\\)|$)\"\n",
        "after": "_SETTEI_N = r\"設定[1-6](?![0-9０-９])\"\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の札の「設定6濃厚」を出どころの照合で6濃と読んで断る★",
        "file": "scripts/add_items.py",
        "before": "                        texts.append(re.sub(_SETTEI_N, \"設定\", r[k]) if isinstance(r[k], str) else \"\")\n",
        "after": "                        texts.append(r[k] if isinstance(r[k], str) else \"\")\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の札で数の値を持つ異体字（廿・貮など）を通す★",
        "file": "scripts/add_items.py",
        "before": "                                                         or _ud.numeric(ch, None) is not None\n",
        "after": "                                                         or False\n",
        "run": ["scripts/add_items.py"],
    },
    # ★★リセット期待値：題にリセットの語が無い「天井短縮時」の表（2026-11-27）★★
    {
        "why": "★リセット期待値：短縮の逐語に「設定変更・リセット」の語が無くても通す（ST後だけの短縮の表で並べる）★",
        "file": "scripts/reset_ev.py",
        "before": "                    if not (any(w in sh for w in (\"リセット\", \"設定変更\")) and \"短縮\" in sh):\n",
        "after": "                    if not (\"短縮\" in sh):\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値：設定変更の逐語に「短縮」の語が無くても通す（天井の短縮と関係ない文で表を受け取る）★",
        "file": "scripts/reset_ev.py",
        "before": "                    if not (any(w in sh for w in (\"リセット\", \"設定変更\")) and \"短縮\" in sh):\n",
        "after": "                    if not (any(w in sh for w in (\"リセット\", \"設定変更\"))):\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値：取り直した本文で照らすのを決まった4つの引用だけにする（短縮の逐語が本文に無くても通す）★",
        "file": "scripts/reset_ev.py",
        "before": "    for k in rec[\"quotes\"]:\n        if flat(rec[\"quotes\"][k]) not in body:\n",
        "after": "    for k in QUOTE_KEYS:\n        if flat(rec[\"quotes\"][k]) not in body:\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★リセット期待値：決まっていない名前の引用を受け取る★",
        "file": "scripts/reset_ev.py",
        "before": "        elif not isinstance(q, dict) or set(q) - {SHORT_KEY} != set(QUOTE_KEYS):\n",
        "after": "        elif not isinstance(q, dict) or not set(QUOTE_KEYS) <= set(q):\n",
        "run": ["scripts/reset_ev.py"],
    },
    {
        "why": "★大手との差：設定示唆の欄でない表でも「設定N」の数字を照合から外す★",
        "file": "scripts/add_items.py",
        "before": "                        texts.append(re.sub(_SETTEI_N, \"設定\", c) if _settei_tbl else c)\n",
        "after": "                        texts.append(re.sub(_SETTEI_N, \"設定\", c))\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の表の札に、描画に無い強さの印を受け取る★",
        "file": "scripts/add_items.py",
        "before": "                            if set(c) != {\"text\", \"badge\"} or c.get(\"badge\") not in _gt_b._BADGE_VALUES \\\n",
        "after": "                            if set(c) != {\"text\", \"badge\"} \\\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★確定値：記事に足す項目の数字（item_values）を新台の材料へ混ぜる★",
        "file": "scripts/confirmed_values.py",
        "before": "        if where == \"add_items\":\n            continue                       # ★材料には入れない★（add_items だけが読む）\n",
        "after": "        if False:\n            continue                       # ★材料には入れない★（add_items だけが読む）\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：数を含まない表示値も item_values に受け取る★",
        "file": "scripts/confirmed_values.py",
        "before": "        \"values\": (_re.compile(r\"^(?=.*[0-9０-９])(?![/／])[^|]{1,40}(?<![/／])$\"),\n",
        "after": "        \"values\": (_re.compile(r\"^.{1,40}$\"),\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★大手との差：item_values の表示値を、まるごとでなく数ごとに照合する（42/8192 が通る）★",
        "file": "scripts/add_items.py",
        "before": "    for t in [mask_items(t0, items) for t0 in texts]:\n",
        "after": "    for t in texts:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：item_values の数をばらして「出どころのある数」に足す★",
        "file": "scripts/add_items.py",
        "before": "            continue                       # ★数をばらして使わない★（item_strings と mask_items が見る）\n",
        "after": "            pass\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：item_values の表示値の前に数の続き・符号があっても伏せる（11/8192・-1/8192）★",
        "file": "scripts/add_items.py",
        "before": "_ITEM_BEFORE = r\"0-9０-９.．,，/／+＋\\-−－‐‑–—―▲△*\"",
        "after": "_ITEM_BEFORE = \"　\"",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：item_values の表示値の後ろに数の続きがあっても伏せる（1/81920）★",
        "file": "scripts/add_items.py",
        "before": "_ITEM_AFTER = \"0-9０-９.．,，/／%％‰‱\"\n",
        "after": "_ITEM_AFTER = \"　\"\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の欄の表に丸数字・漢数字を書ける★",
        "file": "scripts/add_items.py",
        "before": "                        if _settei_tbl and any((_nm_t.is_numeral_char(ch) or ch in _KANJI_DIGITS\n",
        "after": "                        if False and any((_nm_t.is_numeral_char(ch) or ch in _KANJI_DIGITS\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★確定値：item_values で、引用では符号つきの数を符号なしの値で受け取る★",
        "file": "scripts/confirmed_values.py",
        "before": "                if token_in_quote(token, q) and not unsigned_in_quote(token, q):\n",
        "after": "                if False:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★育成：出典から記録した文が消えた項目の数字で、足した欄を持ち越す★",
        "file": "scripts/grow_machine.py",
        "before": "    conf = {f: r0 for f, r0 in (conf or {}).items() if f not in _gone}\n",
        "after": "    conf = dict(conf or {})\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：足した欄の item_values の表示値を照合に使わない★",
        "file": "scripts/grow_machine.py",
        "before": "    return not _ai._numbers_ok(texts, pool, frozenset(rec), _ai.item_strings(fields, conf or {}))\n",
        "after": "    return not _ai._numbers_ok(texts, pool, frozenset(rec))\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★大手との差：item_values の表示値の前に符号と空白（- 500枚）があっても伏せる★",
        "file": "scripts/add_items.py",
        "before": "        text = re.sub(r\"(?<![%s])(?<![%s] )(?:\\*\\*)?%s(?!(?:\\*\\*)?\\s*(?:[%s]%s))(?:\\*\\*)?\"\n",
        "after": "        text = re.sub(r\"(?<![%s])(?<![%s]　)(?:\\*\\*)?%s(?!(?:\\*\\*)?\\s*(?:[%s]%s))(?:\\*\\*)?\"\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：設定示唆の欄の表に全角マイナスつきの数を書ける★",
        "file": "scripts/add_items.py",
        "before": "                        if _settei_tbl and re.search(r\"[－−‐―ー‑–—]\\s*[0-9０-９]\", c):\n",
        "after": "                        if False:\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★育成：名指しした確定値が出典から消えても、別の欄の同じ数で足した欄を持ち越す★",
        "file": "scripts/grow_machine.py",
        "before": "    if set(fields) & {str(g) for g in (gone or ())}:\n",
        "after": "    if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：持ち越した欄が名指しした確定値を、書く直前の確かめ直しの対象に入れない★",
        "file": "scripts/grow_machine.py",
        "before": "                             | set(_carried_f))\n",
        "after": "                             )\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★チェッカー：確かめた天井がまいるなのに、単位を書かずにG数のチェッカーを作れる★",
        "file": "scripts/checker_verdict.py",
        "before": "    if not ck and not nums:\n",
        "after": "    if False:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★大手との差：item_values の照合で空白の連なりを詰めない（-  500枚 が通る）★",
        "file": "scripts/add_items.py",
        "before": "    text = re.sub(r\"[\\s　]+\", \" \", text)\n",
        "after": "    pass\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：item_values の表示値の後ろの空白つきの％（1/8192 %）を見ない★",
        "file": "scripts/add_items.py",
        "before": "        text = re.sub(r\"(?<![%s])(?<![%s] )(?:\\*\\*)?%s(?!(?:\\*\\*)?\\s*(?:[%s]%s))(?:\\*\\*)?\"\n",
        "after": "        text = re.sub(r\"(?<![%s])(?<![%s] )(?:\\*\\*)?%s(?!(?:\\*\\*)?(?:[%s]%s))(?:\\*\\*)?\"\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：足した欄の数字の出どころに、照合した item_values の表示値を控えない★",
        "file": "scripts/add_items.py",
        "before": "                    | {f\"{s0}|item:{f}\" for t0 in texts for s0 in items_used(t0, item_strings(fields, confirmed))\n",
        "after": "                    | {f\"{s0}|item:{f}\" for t0 in texts for s0 in []\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：照合に使っていない短い表示値まで出どころに控える（約500枚 と 500枚）★",
        "file": "scripts/add_items.py",
        "before": "        if nxt != cur:\n            used.append(s0)\n",
        "after": "        if s0 in text:\n            used.append(s0)\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：数で終わる表示値（500）の後ろに単位（G・ゲーム）を足せる★",
        "file": "scripts/add_items.py",
        "before": "        after = _ITEM_AFTER + (_ITEM_UNIT_AFTER if s1[-1:].isdigit() else \"\")\n",
        "after": "        after = _ITEM_AFTER\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：表示値の全角空白をそろえない（出典どおりの 1　/　8192 が通らない）★",
        "file": "scripts/add_items.py",
        "before": "        s1 = re.sub(r\"[\\s　]+\", \" \", s0)\n",
        "after": "        s1 = s0\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★育成：持ち越した欄があっても、項目に結び付かない問題（公式URLが別の機種）で止めない★",
        "file": "scripts/grow_machine.py",
        "before": "    if _carried_f:\n        _bad_c += ",
        "after": "    if False:\n        _bad_c += ",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★確定値：item_values で、引用の端にある値（本文で前に負号があるかもしれない）を受け取る★",
        "file": "scripts/confirmed_values.py",
        "before": "            if mo.start() < 1 or mo.end() >= len(q):\n                continue                   # ★引用の端に触れる出現は数えない★\n",
        "after": "            if False:\n                continue                   # ★引用の端に触れる出現は数えない★\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values の出現の境目を見ない（500.5 の 500・1,500 の 500 を値にできる）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if f1[-1:].isnumeric() and _num_edge(q, mo.end(), 1):\n                continue                   # ★別の数の一部（右）★\n",
        "after": "            if False:\n                continue                   # ★別の数の一部（右）★\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values の出現の左の境目を見ない（1,500 の 500 を値にできる）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if f1[:1].isnumeric() and _num_edge(q, mo.start() - 1, -1):\n                continue                   # ★別の数の一部（左）★\n",
        "after": "            if False:\n                continue                   # ★別の数の一部（左）★\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★育成：名指しした確定値が取り消されても、足した欄を持ち越す★",
        "file": "scripts/grow_machine.py",
        "before": "        if _miss:\n            return False\n        rec |= set(frec)\n",
        "after": "        rec |= set(frec)\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：名指しした item_values を訂正しても、足した欄を持ち越す★",
        "file": "scripts/grow_machine.py",
        "before": "                if num not in _in:\n                    return False\n",
        "after": "                if False:\n                    return False\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★育成：item_values の訂正を、名指しした全項目の値でまとめて見る（別の項目の同じ値が訂正を隠す）★",
        "file": "scripts/grow_machine.py",
        "before": "                _in = set(_ai.item_strings([src[5:]], conf or {})) if src.startswith(\"item:\") else _items_now\n",
        "after": "                _in = _items_now\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★大手との差：太字の印（**）を外さずに見る（**500**万枚 で桁を変えられる）★",
        "file": "scripts/add_items.py",
        "before": "        text = re.sub(r\"(?<![%s])(?<![%s] )(?:\\*\\*)?%s(?!(?:\\*\\*)?\\s*(?:[%s]%s))(?:\\*\\*)?\"\n",
        "after": "        text = re.sub(r\"(?<![%s])(?<![%s] )(?:\\*\\*)?%s(?!\\s*(?:[%s]%s))(?:\\*\\*)?\"\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★確定値：item_values で、範囲の区切り（100-500枚）を符号つきの値（-500枚）として受け取る★",
        "file": "scripts/confirmed_values.py",
        "before": "            if f1[:1] in _SIGN_CHARS and _re.search(ITEM_RANGE_BEFORE, q[:mo.start()]):\n",
        "after": "            if False:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、単位を落とした値（42%→42）を受け取る★",
        "file": "scripts/confirmed_values.py",
        "before": "            if f1[-1:].isdigit() and _re.match(_ITEM_UNIT_NEXT, q[mo.end():]):\n",
        "after": "            if False:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★育成：持ち越した欄が名指しした確定値を確かめ直せなくても書く★",
        "file": "scripts/grow_machine.py",
        "before": "    if _bad_c:\n        out[\"problems\"] += [f\"控えを確かめ直せません: {x}\" for x in _bad_c]\n",
        "after": "    if False:\n        out[\"problems\"] += [f\"控えを確かめ直せません: {x}\" for x in _bad_c]\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★チェッカー：まいるの機種の文の「500G」「500 G」を見ない★",
        "file": "scripts/checker_verdict.py",
        "before": "    return [\"G表記（\" + mo.group(0) + \"）\" for mo in re.finditer(r\"[0-9０-９]\\s*(?:[GＧgｇ]|ゲーム|ｹﾞｰﾑ)\", text)]\n",
        "after": "    return []\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★チェッカー：新しく作るとき、交換率ごと・回数の行の検査を作る前の単位（G）で見る★",
        "file": "scripts/checker_verdict.py",
        "before": "        _mu = m if ck else dict(m, checker={\"unit\": _unit})\n",
        "after": "        _mu = m\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★大手との差：数だけの表示値の後ろの半角カナ・周を単位と見ない／中点を単位と見る★",
        "file": "scripts/add_items.py",
        "before": "_ITEM_UNIT_AFTER = \"A-Za-zＡ-Ｚａ-ｚ枚回円個秒倍周十百千万億兆゠-ヺー-ヿｦ-ﾟ\"",
        "after": "_ITEM_UNIT_AFTER = \"A-Za-zＡ-Ｚａ-ｚ枚回円個秒倍゠-ヿ\"",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★育成：出どころの控えを最後の「|」で分ける（項目名の「|」で読み違える）★",
        "file": "scripts/grow_machine.py",
        "before": "            if \"|item:\" in str(sv):\n",
        "after": "            if False:\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★大手との差：数だけの表示値の後ろの「まいる」を単位と見ない★",
        "file": "scripts/add_items.py",
        "before": "        unit_tail = \"|まいる\" if s1[-1:].isdigit() else \"\"\n",
        "after": "        unit_tail = \"\"\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：符号で始まる表示値の前が「数＋単位」でも伏せる（100枚-500枚 を足せる）★",
        "file": "scripts/add_items.py",
        "before": "    return s1[:1] in \"+＋-−－‐‑–—―▲△\" and bool(re.search(_rng, mo.string[:mo.start()]))\n",
        "after": "    return False\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★大手との差：太字の内側から照合を始めて、左の符号を見落とす（-**500枚**）★",
        "file": "scripts/add_items.py",
        "before": "_ITEM_BEFORE = r\"0-9０-９.．,，/／+＋\\-−－‐‑–—―▲△*\"",
        "after": "_ITEM_BEFORE = r\"0-9０-９.．,，/／+＋\\-−－‐‑–—―▲△\"",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★確定値：範囲の区切りの判定で、数のあとに単位以外の語があっても範囲とみなす（設定6の差枚は-500枚 を断る）★",
        "file": "scripts/confirmed_values.py",
        "before": "ITEM_RANGE_BEFORE = r\"[0-9]\\s?(?:[%％‰‱A-Za-zＡ-Ｚａ-ｚ枚回円個秒倍周十百千万億兆゠-ヺー-ヿｦ-ﾟ]{1,4}|まいる)?\\s?$\"\n",
        "after": "ITEM_RANGE_BEFORE = r\"[0-9][^\\s0-9、。,，:：]{0,4}\\s?$\"\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★大手との差：範囲の判定で全角の数字と先に伏せた表示値を数と見ない（１００枚-500枚・100.0枚-500枚）★",
        "file": "scripts/add_items.py",
        "before": "    _rng = _cv.ITEM_RANGE_BEFORE.replace(\"[0-9]\", \"[0-9０-９〓]\", 1)\n",
        "after": "    _rng = _cv.ITEM_RANGE_BEFORE\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★確定値：item_values で、複合単位の前半（2.5枚/G の 2.5枚）を値にできる★",
        "file": "scripts/confirmed_values.py",
        "before": "                if not (_u and _nx and _nx.group(1) == _u and _nx.end() < len(q) - mo.end()):\n",
        "after": "            if False:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、複合単位や分数の後ろ半分（2.5枚/1G の 1G）を値にできる★",
        "file": "scripts/confirmed_values.py",
        "before": "                if not (_u and _pv and _pv.group(1) == _u and not _re.match(_UNIT_CONT, q[mo.end():])):\n",
        "after": "            if False:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★大手との差：記事の側の数を、足す文と違う空白の形で読む（- 500枚 を 500枚 から作れる）★",
        "file": "scripts/add_items.py",
        "before": "    return _ds.number_pool(_ws(detail), _ws(row))\n",
        "after": "    return _ds.number_pool(detail, row)\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★確定値：item_values で、「/」の右側の単位が引用の端まで続いていても並べた書き方とみなす★",
        "file": "scripts/confirmed_values.py",
        "before": "                if not (_u and _nx and _nx.group(1) == _u and _nx.end() < len(q) - mo.end()):\n",
        "after": "                if not (_u and _nx and _nx.group(1) == _u):\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、「/」の右側の値の単位の語が続いていても並べた書き方とみなす（1回/500回転 の 500回）★",
        "file": "scripts/confirmed_values.py",
        "before": "                if not (_u and _pv and _pv.group(1) == _u and not _re.match(_UNIT_CONT, q[mo.end():])):\n",
        "after": "                if not (_u and _pv and _pv.group(1) == _u):\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、「/」のある式の単位の途中（500回転/1000回転 の 500回）を値にできる★",
        "file": "scripts/confirmed_values.py",
        "before": "            if _re.match(_UNIT_CONT, _rest) and (_re.search(r\"[/／]\", f1) or _re.match(_UNIT_CONT + r\"+\\s*[/／]\", _rest)):\n",
        "after": "            if False:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、単位の続きの字に普通の漢字（程度）まで含める★",
        "file": "scripts/confirmed_values.py",
        "before": "_UNIT_CONT = r\"[A-Za-zＡ-Ｚａ-ｚ%％‰‱枚回円個秒倍周期転点ァ-ヺー]\"\n",
        "after": "_UNIT_CONT = r\"[A-Za-zＡ-Ｚａ-ｚ%％‰‱一-龥ァ-ヺー]\"\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、±つきの数を符号なしの値として受け取る★",
        "file": "scripts/confirmed_values.py",
        "before": "_SIGN_CHARS = \"+＋-−－‐‑–—―▲△±\"",
        "after": "_SIGN_CHARS = \"+＋-−－‐‑–—―▲△\"",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、後ろに範囲・誤差が続く数（100-500枚 の 100・500枚±50枚 の 500枚）を値にできる★",
        "file": "scripts/confirmed_values.py",
        "before": "                    or _re.match(r\"\\s*(?:[〜~～±〓]|[-−－‐‑–—―]\\s*[0-9])\", _rest):\n",
        "after": "                    or False:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、「〜」でつながった範囲の片側（150〜300枚 の 300枚）を値にできる★",
        "file": "scripts/confirmed_values.py",
        "before": "            _gm = _re.search(r\"[〜~～](\\s?[^0-9〜~～。、,，.．!！?？\\s]{0,4}\\s?)$\", q[:mo.start()])\n",
        "after": "            _gm = None\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、「〜」の判定が句読点・空白をまたぐ（月曜〜金曜。300枚 を断る）★",
        "file": "scripts/confirmed_values.py",
        "before": "            _gm = _re.search(r\"[〜~～](\\s?[^0-9〜~～。、,，.．!！?？\\s]{0,4}\\s?)$\", q[:mo.start()])\n",
        "after": "            _gm = _re.search(r\"[〜~～]([^0-9〜~～]{0,4}\\s?)$\", q[:mo.start()])\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、「〜」の後ろの空白で範囲の判定が途切れる（150枚 〜 300枚 の 300枚）★",
        "file": "scripts/confirmed_values.py",
        "before": "            _gm = _re.search(r\"[〜~～](\\s?[^0-9〜~～。、,，.．!！?？\\s]{0,4}\\s?)$\", q[:mo.start()])\n",
        "after": "            _gm = _re.search(r\"[〜~～]([^0-9〜~～。、,，.．!！?？\\s]{0,4}\\s?)$\", q[:mo.start()])\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、「〜」より前に開いた括弧が閉じても範囲を切らない（（月曜〜金曜）300枚 を断る）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if (_gm and not (_re.search(r\"[）)」』】\\]]\", _gm.group(1))\n",
        "after": "            if (_gm and not (False\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、「〜」のあとの括弧（〜（約）300枚）でも範囲を切る★",
        "file": "scripts/confirmed_values.py",
        "before": "                             and not _re.search(r\"[（(「『【\\[]\", _gm.group(1)))) \\\n",
        "after": "                             and True)) \\\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、符号で始まらない値の直前に符号があっても受け取る（−500枚 から 500枚）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if (f1[:1].isnumeric() or (f1[:1] in \".．\" and f1[1:2].isnumeric())) \\\n",
        "after": "            if False \\\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、小数点で始まる値を数の途中（−0.5枚 の .5枚）から取れる★",
        "file": "scripts/confirmed_values.py",
        "before": "            if f1[:1] in \".．\" and q[mo.start() - 1:mo.start()].isdigit():\n",
        "after": "            if False:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、語で始まる値の直前の区切りのダッシュも符号と読む（— 最大500枚 を断る）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if (f1[:1].isnumeric() or (f1[:1] in \".．\" and f1[1:2].isnumeric())) \\\n",
        "after": "            if (f1[:1] not in _SIGN_CHARS) \\\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values で、小数点で始まる値（.5枚）の直前の符号を見ない（−.5枚 から .5枚）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if (f1[:1].isnumeric() or (f1[:1] in \".．\" and f1[1:2].isnumeric())) \\\n",
        "after": "            if (f1[:1].isnumeric()) \\\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★チェッカー：まいるの機種でも、早見表の天井（G数）を混ぜる★",
        "file": "scripts/checker_verdict.py",
        "before": "    if unit == \"G\" and (n := _lead_int(v)) is not None:\n",
        "after": "    if (n := _lead_int(v)) is not None:\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★チェッカー：すでにチェッカーがある機種の単位を決定で書き換えられる★",
        "file": "scripts/checker_verdict.py",
        "before": "    if \"unit\" in dec and ((ck and str(dec.get(\"unit\") or \"\") != str(ck.get(\"unit\") or \"G\"))\n",
        "after": "    if \"unit\" in dec and (False\n",
        "run": ["scripts/checker_verdict.py"],
    },
    {
        "why": "★チェッカー：新しく作るチェッカーの単位を、決定に書いてもGにする★",
        "file": "scripts/checker_verdict.py",
        "before": "    ck.setdefault(\"unit\", checker_unit(m, dec))\n",
        "after": "    ck.setdefault(\"unit\", \"G\")\n",
        "run": ["scripts/checker_verdict.py"],
    },
    # ─── 2026-11-29・表の行の分数を設定の並びと読まない／「設定6濃厚」の読み方 ────────────
    {
        "why": "★関所：設定の並びの欠番を見ない（設定1/2/4/5/6 を通す）★",
        "file": "scripts/gates.py",
        "before": "           or _absent_long_setting(v) for v in variants) or any(_enum_missing_setting(v, mask=e) for v, e in zip(variants, _evars)):\n",
        "after": "           or _absent_long_setting(v) for v in variants):\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★足す項目：本文の「設定6濃厚」の6を「6濃」と読んで断る★",
        "file": "scripts/add_items.py",
        "before": "    return _dn.numbers_with_unit(_SETTEI_WORD.sub(r\"\\1 \", text) if isinstance(text, str) else text)\n",
        "after": "    return _dn.numbers_with_unit(text)\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★足す項目：空白入りの「設定 6濃厚」を「6濃」と読んで断る★",
        "file": "scripts/add_items.py",
        "before": "_SETTEI_WORD = re.compile(r\"(設定\\s*[1-6１-６])(?=以上|以下|濃厚|否定|示唆|確定|期待|優遇)\")\n",
        "after": "_SETTEI_WORD = re.compile(r\"(設定[1-6１-６])(?=以上|以下|濃厚|否定|示唆|確定|期待|優遇)\")\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★足す項目：数字の出どころの控えだけ、照合と違う読み方（6濃）で控える★",
        "file": "scripts/add_items.py",
        "before": "                    for t0 in texts for nu in _numbers_in(t0)}\n",
        "after": "                    for t0 in texts for nu in __import__(\"decide_now\").numbers_with_unit(t0)}\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★足す項目：数字のすぐ後ろの字を単位と読んで断ったとき、助詞を挟む書き方を案内しない★",
        "file": "scripts/add_items.py",
        "before": "                     \"（独立2出典で確かめて confirmed_values.py --record し、fields に名指しする）\" + _UNIT_HINT)\n",
        "after": "                     \"（独立2出典で確かめて confirmed_values.py --record し、fields に名指しする）\")\n",
        "run": ["scripts/add_items.py"],
    },
    {
        "why": "★関所：セルの一部だけが数でも区切りを変える（設定1/2/3/4/5｜12月は5段階のみ搭載 を見落とす）★",
        "file": "scripts/gates.py",
        "before": "    m = re.fullmatch(_NUMVAL_CELL, x) if isinstance(x, str) else None\n",
        "after": "    m = re.match(_NUMVAL_CELL, x) if isinstance(x, str) else None\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★関所：1けたどうしの分数のセルも区切りを変える（設定1/2｜4/5 の欠番を見落とす）★",
        "file": "scripts/gates.py",
        "before": "        return len(den) >= 2\n",
        "after": "        return True\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★関所：1けたの数だけのセルも区切りを変える（設定1/2｜4 の欠番を見落とす）★",
        "file": "scripts/gates.py",
        "before": "    return len(whole) >= 2\n",
        "after": "    return True\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★関所：%のセルを数とみなさない（設定3｜5% を設定の並びと読む）★",
        "file": "scripts/gates.py",
        "before": "    if pct:\n        return True\n",
        "after": "    if False:\n        return True\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★独立監査：セルの一部だけが数でも区切りを変える（設定1/2/3/4/5｜12月は5段階のみ搭載 を見落とす）★",
        "file": "scripts/audit_public.py",
        "before": "    m = re.fullmatch(_NUMVAL_CELL, x) if isinstance(x, str) else None\n",
        "after": "    m = re.match(_NUMVAL_CELL, x) if isinstance(x, str) else None\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★独立監査：1けたどうしの分数のセルも区切りを変える（設定1/2｜4/5 の欠番を見落とす）★",
        "file": "scripts/audit_public.py",
        "before": "        return len(den) >= 2\n",
        "after": "        return True\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★独立監査：1けたの数だけのセルも区切りを変える（設定1/2｜4 の欠番を見落とす）★",
        "file": "scripts/audit_public.py",
        "before": "    return len(whole) >= 2\n",
        "after": "    return True\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★独立監査：%のセルを数とみなさない（設定3｜5% を設定の並びと読む）★",
        "file": "scripts/audit_public.py",
        "before": "    if pct:\n        return True\n",
        "after": "    if False:\n        return True\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★関所：数のセルを置き換えずにつなぐ（設定3 / 1/6694 を設定3・1・6と読み節ごと止める）★",
        "file": "scripts/gates.py",
        "before": "    xs = [x for x in ((re.sub(r\"[0-9０-９]\", NUM_MARK, _to_display(p)) if _numval_cell(p) else _to_display(p))\n",
        "after": "    xs = [x for x in ((_to_display(p))\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★関所：数のセルかを表示の形で見る（設定1/2｜4<br>5 の欠番を見落とす）★",
        "file": "scripts/gates.py",
        "before": "    xs = [x for x in ((re.sub(r\"[0-9０-９]\", NUM_MARK, _to_display(p)) if _numval_cell(p) else _to_display(p))\n",
        "after": "    xs = [x for x in ((re.sub(r\"[0-9０-９]\", NUM_MARK, _to_display(p)) if _numval_cell(_to_display(p)) else _to_display(p))\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★関所：数のセルを置き換えずに外す（左右が詰まり日付の数を並びに取り込む・「のみ」が届く）★",
        "file": "scripts/gates.py",
        "before": "NUM_MARK = \"＃\"\n",
        "after": "NUM_MARK = \"\"\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★独立監査：並びの判定の文で数のセルを置き換えない（表の行の分数を設定の並びと読む）★",
        "file": "scripts/audit_public.py",
        "before": "    j.enum_text = \" / \".join(re.sub(r\"[0-9０-９]\", \"＃\", x) if _numval_cell(x) else x for x in xs)\n",
        "after": "    j.enum_text = \" / \".join(xs)\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★独立監査：並びの判定の文で数のセルを外す（左右が詰まり日付の数を並びに取り込む）★",
        "file": "scripts/audit_public.py",
        "before": "    j.enum_text = \" / \".join(re.sub(r\"[0-9０-９]\", \"＃\", x) if _numval_cell(x) else x for x in xs)\n",
        "after": "    j.enum_text = \" / \".join(x for x in xs if not _numval_cell(x))\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★独立監査：数のセルを置き換えた文をほかの判定にも使う（2000｜円以上の期待値 を見落とす）★",
        "file": "scripts/audit_public.py",
        "before": "    j = _Joined(\" / \".join(xs))\n",
        "after": "    j = _Joined(\" / \".join(\"＃\" if _numval_cell(x) else x for x in xs))\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★独立監査：並びの判定に、数のセルを置き換えた文を使わない★",
        "file": "scripts/audit_public.py",
        "before": "    et = getattr(raw, \"enum_text\", None)\n",
        "after": "    et = None\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★関所：数のセルを1字の「＃」に縮める（設定1・2｜0.25%｜終了時のみ出現 で「のみ」が届く）★",
        "file": "scripts/gates.py",
        "before": "    xs = [x for x in ((re.sub(r\"[0-9０-９]\", NUM_MARK, _to_display(p)) if _numval_cell(p) else _to_display(p))\n",
        "after": "    xs = [x for x in ((NUM_MARK if _numval_cell(p) else _to_display(p))\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★独立監査：数のセルを1字の「＃」に縮める（設定1・2｜0.25%｜終了時のみ出現 で「のみ」が届く）★",
        "file": "scripts/audit_public.py",
        "before": "    j.enum_text = \" / \".join(re.sub(r\"[0-9０-９]\", \"＃\", x) if _numval_cell(x) else x for x in xs)\n",
        "after": "    j.enum_text = \" / \".join(\"＃\" if _numval_cell(x) else x for x in xs)\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★独立監査：直接の断定も数のセルを置き換えた文で見る（設定｜3.0｜は非搭載 を見落とす）★",
        "file": "scripts/audit_public.py",
        "before": "    return any(_enum_missing(v, mask=e) for v, e in zip(variants, masks)) or any(_absent_direct(v) for v in variants)\n",
        "after": "    return any(_enum_missing(v, mask=e) or _absent_direct(e) for v, e in zip(variants, masks))\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★関所：並びを数のセルを置き換えた文で探す（設定1・2・3・4、｜4%｜上記の設定のみ搭載 で8字の位置がずれる）★",
        "file": "scripts/gates.py",
        "before": "           or _absent_long_setting(v) for v in variants) or any(_enum_missing_setting(v, mask=e) for v, e in zip(variants, _evars)):\n",
        "after": "           or _absent_long_setting(v) for v in variants) or any(_enum_missing_setting(e or v) for v, e in zip(variants, _evars)):\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★関所：番号を数えるとき数のセルの数字を除かない（設定3 / 1/6694 を設定3・1・6と読む）★",
        "file": "scripts/gates.py",
        "before": "                       if re.fullmatch(_ONE, text[i]) and (mask is None or mask[i] == text[i])})\n",
        "after": "                       if re.fullmatch(_ONE, text[i])})\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★独立監査：番号を数えるとき数のセルの数字を除かない（表の行の分数を設定の並びと読む）★",
        "file": "scripts/audit_public.py",
        "before": "                   if _ONE.fullmatch(text[i]) and (mask is None or mask[i] == text[i])})\n",
        "after": "                   if _ONE.fullmatch(text[i])})\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★独立監査：並びを数のセルを置き換えた文で探す（4%｜上記の設定のみ搭載 で8字の位置がずれる）★",
        "file": "scripts/audit_public.py",
        "before": "    return any(_enum_missing(v, mask=e) for v, e in zip(variants, masks)) or any(_absent_direct(v) for v in variants)\n",
        "after": "    return any(_enum_missing(e) for e in masks) or any(_absent_direct(v) for v in variants)\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★関所：数のセルがあるのに mask を作らない（設定3 / 1/6694 を設定3・1・6と読む）★",
        "file": "scripts/gates.py",
        "before": "    _et = enum_join(parts) if _has_num else None\n",
        "after": "    _has_num = False; _et = None\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★関所：区切りを詰めた形にも元の形の置き換え文を渡す（設定1・2・｜4% の 4 を設定4と数える）★",
        "file": "scripts/gates.py",
        "before": "    _evars = (_et, re.sub(r\"\\s*[/／|｜]\\s*\", \"\", _et), re.sub(r\"\\s*[/／|｜]\\s*\", \" \", _et), re.sub(_sep + \"+\", \"\", _et)) if _has_num else (None,) * 4\n",
        "after": "    _evars = (_et,) * 4 if _has_num else (None,) * 4\n",
        "run": ["scripts/gates.py"],
    },
    {
        "why": "★独立監査：区切りを詰めた形にも元の形の置き換え文を渡す（設定1・2・｜4% の 4 を設定4と数える）★",
        "file": "scripts/audit_public.py",
        "before": "    return (shown, re.sub(r\"\\s*[/／|｜]\\s*\", \" \", shown), re.sub(r\"\\s*[/／|｜]\\s*\", \"\", shown))\n",
        "after": "    return (shown, shown, shown)\n",
        "run": ["scripts/audit_public.py"],
    },
    {
        "why": "★記事直し：設定示唆の札の行の名指し（sections[i].rows[k]）を読まない（同じ札の文字が何行もある記事を直せない）★",
        "file": "scripts/decide_now.py",
        "before": "    m = _SETTEI_AT.match(str(where or \"\"))\n",
        "after": "    m = None\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★記事直し：札の行の名指しで、type が settei でない節の rows も直せてしまう★",
        "file": "scripts/decide_now.py",
        "before": "        if not (isinstance(sec, dict) and sec.get(\"type\") == \"settei\"):\n            return None\n        row = sec[\"rows\"][st[1]]\n",
        "after": "        row = sec[\"rows\"][st[1]]\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★記事直し：札の行の名指しで一部の直しも受ける（文の切れ目で数値の検査を抜けられる）★",
        "file": "scripts/decide_now.py",
        "before": "                if isinstance(_sr.get(k), str) and _sr[k] == before]\n",
        "after": "                if isinstance(_sr.get(k), str) and before in _sr[k]]\n",
        "run": ["scripts/decide_now.py"],
    },
    # ─── 2026-12-07・パチ7の新着記事の欄（新台タスクの自己修正） ─────────
    {
        "why": "★パチ7の新着記事の欄を落とさない"
               "（★取るたびに読む文字の指紋が変わり、2AIの「材料に使う」の控えが"
               "次に取った瞬間に失効する★）★",
        "file": "assets/data/directory-catalogs.json",
        "before": '"class": "articleListBar"',
        "after": '"class": "notArticleListBar"',
        "run": ["scripts/user_area.py"],
    },
    # ─── 2026-12-08・新台の見張りが日付をまたいだ回を数え違えていた ─────────
    {
        "why": "★この日のログの頭にある前の晩の終了まで数える"
               "（★開始3・終了4を「途中で止まった」と誤報し、"
               "逆にこの日の途中死を頭の終了で打ち消して黙る★）★",
        "file": "scripts/add_machine_health.py",
        "before": "    ends = str(text).split(START_MARK, 1)[1].count(END_MARK)\n",
        "after": "    ends = str(text).count(END_MARK)\n",
        "run": ["scripts/add_machine_health.py"],
    },
    # ─── 2026-12-08・モードごとの当たりやすいゲーム数の表（◎○△・Codex review358/359） ─────────
    {
        "why": "★grid：2AIの表の指紋を比べない"
               "（★状態が同じ HAS なら、片方が◎・片方が△の表でも控えられる★）★",
        "file": "scripts/mode_verdict.py",
        "before": "        if str(d.get(\"table_fp\") or \"\") != want:\n",
        "after": "        if False:\n",
        "run": ["scripts/mode_verdict.py"],
    },
    {
        "why": "★grid：行のゲーム数が引用の中にあるかを見ない"
               "（★出典に無いゲーム数の行を言うだけで足せる★）★",
        "file": "scripts/mode_verdict.py",
        "before": "        if not _mg.numbers_in_quote(row, text):\n",
        "after": "        if False:\n",
        "run": ["scripts/mode_verdict.py"],
    },
    {
        "why": "★grid：ゲーム数の重なり・逆順を見ない"
               "（★100G と 100〜200G の両方に答えがある表が出る★）★",
        "file": "scripts/mode_grid.py",
        "before": "        elif prev is not None and sp[0] <= prev[1]:\n",
        "after": "        elif False:\n",
        "run": ["scripts/mode_grid.py"],
    },
    {
        "why": "★grid：使ったページが読めない日も記事を書く"
               "（★確かめていない表を入れる・古い表を消す★）★",
        "file": "scripts/mode_apply.py",
        "before": "        if gst == \"UNREADABLE\":\n",
        "after": "        if False:\n",
        "run": ["scripts/mode_apply.py"],
    },
    {
        "why": "★grid：使ったページの中身が変わっても表を入れる"
               "（★出典が訂正されたのに古い◎○△が残る＝quick_check は下位ページの書き換えを見ない★）★",
        "file": "scripts/mode_apply.py",
        "before": "        if got.get(u) != want:\n",
        "after": "        if False:\n",
        "run": ["scripts/mode_apply.py"],
    },
    {
        "why": "★grid の割り当て：反映した控えの指紋を見ずに済みにする"
               "（★新しい控えを反映し損ねた機種が二度と選ばれない★）★",
        "file": "scripts/grid_queue.py",
        "before": "    return bool(isinstance(g, dict) and g.get(\"fp\") and t.get(\"applied_fp\") == g.get(\"fp\"))\n",
        "after": "    return bool(isinstance(g, dict) and g.get(\"fp\") and t.get(\"applied_fp\"))\n",
        "run": ["scripts/grid_queue.py"],
    },
    {
        "why": "★grid の割り当て：ページが古いままでも済みにする"
               "（★記事データまで書いて止まった機種を済みと数え、読者には表が出ない★）★",
        "file": "scripts/grid_queue.py",
        "before": "    if stale:\n        return \"ページが記事データと合っていません",
        "after": "    if False:\n        return \"ページが記事データと合っていません",
        "run": ["scripts/grid_queue.py"],
    },
    {
        "why": "★grid：同じ節に当たりやすいゲーム数の表を2枚載せても通す（★同じゲーム数に◎と○の両方が出る★）★",
        "file": 'scripts/mode_grid.py',
        "before": '    if len(grids) > 1:\n',
        "after": '    if False:\n',
        "run": ['scripts/mode_grid.py'],
    },
    {
        "why": "★grid：範囲の行の後ろの端のすぐ後ろを見ない（★「101-200.5%」を101〜200Gの根拠にできる★）★",
        "file": 'scripts/mode_grid.py',
        "before": '        pat = (rf"(?<![0-9０-９.]){sp[0]}\\s*(?:G|Ｇ)?\\s*[〜～\\-−]\\s*{sp[1]}{unit}")\n',
        "after": '        pat = (rf"(?<![0-9０-９.]){sp[0]}\\s*(?:G|Ｇ)?\\s*[〜～\\-−]\\s*{sp[1]}")\n',
        "run": ['scripts/mode_grid.py'],
    },
    {
        "why": "★grid：ボーナスの無いAT機の起点（CZ・AT終了後）を選べない"
               "（★ボーナスを含む起点しか無く、通常モードの表を作れない・作ると読み違える★）★",
        "file": 'scripts/mode_grid.py',
        "before": '         "AT終了後", "CZ・AT終了後")\n',
        "after": '         )\n',
        "run": ['scripts/mode_grid.py'],
    },
    {
        "why": "★grid：見出しの起点をボーナス付きに書き換える"
               "（★ボーナスの無い機種の表に「CZ・AT・ボーナス終了後」と出て読み違える・許可リストも同じ関数なので検査を素通り★）★",
        "file": 'scripts/mode_grid.py',
        "before": '    return f"{LABEL}（{scope[\'from\']}からの{unit}・{scope[\'hit\']}の当選）"\n',
        "after": '    return f"{LABEL}（{scope[\'from\'].replace(\'CZ・AT終了後\', \'CZ・AT・ボーナス終了後\')}からの{unit}・{scope[\'hit\']}の当選）"\n',
        "run": ['scripts/mode_grid.py'],
    },
    {
        "why": "★grid：何から数えた何の当選かを見ない（★リセット後のCZとAT後のATの「100G ◎」が同じ見出しで出る★）★",
        "file": 'scripts/mode_grid.py',
        "before": '    sp = scope_problem(core.get("scope"))\n',
        "after": '    sp = ""\n',
        "run": ['scripts/mode_grid.py'],
    },
    {
        "why": "★grid：使ったページを取る途中で読めなければ飛ばす（★取る順番しだいで古い表を消す★）★",
        "file": 'scripts/mode_apply.py',
        "before": '                return "UNREADABLE", f"使ったページを取れません（{u} … {str(e)[:60]}）", fp\n',
        "after": '                continue\n',
        "run": ['scripts/mode_apply.py'],
    },
    {
        "why": "★grid：確かめた控えの指紋と、いまの控えを比べない（★確かめたあとに差し替わった表を載せる★）★",
        "file": 'scripts/build_new_article.py',
        "before": '        if g == "HAS" and isinstance(gv, dict) and gv.get("fp") == grid_fp:\n',
        "after": '        if g == "HAS" and isinstance(gv, dict):\n',
        "run": ['scripts/mode_apply.py'],
    },
    {
        "why": "★grid の割り当て：今日使ったページを取り直して確かめたかを見ずに済みにする（★出典が変わった「無い」を済みにする★）★",
        "file": 'scripts/grid_queue.py',
        "before": '    if c.get("fp") != g.get("fp") or c.get("at") != today or c.get("answer") != want:\n',
        "after": '    if False:\n',
        "run": ['scripts/grid_queue.py'],
    },
    {
        "why": "★grid の割り当て：機種一覧に無い機種も済みにする（★ページの照合が空振りする★）★",
        "file": 'scripts/grid_queue.py',
        "before": '    if slugs is not None and slug not in set(slugs):\n',
        "after": '    if False:\n',
        "run": ['scripts/grid_queue.py'],
    },
    {
        "why": "★grid の割り当て：取り直して変わっていても済みと数える（★古い表を消したのに二度と選ばれない★）★",
        "file": 'scripts/grid_queue.py',
        "before": '    if isinstance(g, dict) and c.get("fp") == g.get("fp") and c.get("answer") == "STALE":\n',
        "after": '    if False:\n',
        "run": ['scripts/grid_queue.py'],
    },
    {
        "why": "★grid の割り当て：やり直しの数に上限を付けない（★期日を大きく過ぎた見直し以外が全部やり直しで埋まる★）★",
        "file": 'scripts/grid_queue.py',
        "before": '        if _r >= RETRY_PER_DAY:\n',
        "after": '        if False:\n',
        "run": ['scripts/grid_queue.py'],
    },
    {
        "why": "★grid の割り当て：見直しで決まらなかった機種をまたすぐ選ぶ（★同じ日に2回選ばれる★）★",
        "file": 'scripts/grid_queue.py',
        "before": '    due = sorted([s for s in eligible if is_done(s, tried, grids) and not recent_fail(s)\n',
        "after": '    due = sorted([s for s in eligible if is_done(s, tried, grids)\n',
        "run": ['scripts/grid_queue.py'],
    },
    {
        "why": "★grid の割り当て：期日を済んだ日に控えず、いまの区分で計算する（★新台でなくなった日に期日超えの知らせが消える★）★",
        "file": 'scripts/grid_queue.py',
        "before": '    due = str(t.get("due_at") or "")\n',
        "after": '    due = ""\n',
        "run": ['scripts/grid_queue.py'],
    },
    {
        "why": "★grid：証拠の集合が変わった日（節ごと消す）に grid の控えを「変わった」と控えない（★表を消したのに済みと数える★）★",
        "file": 'scripts/mode_apply.py',
        "before": '        if gfp:\n',
        "after": '        if False:\n',
        "run": ['scripts/mode_apply.py'],
    },
    {
        "why": "★grid の割り当て：期日超えの先頭枠を、いま済んでいる機種だけから選ぶ（★番人が知らせている機種が選ばれない★）★",
        "file": 'scripts/grid_queue.py',
        "before": '    forced = sorted([s for s in overdue_list(eligible, tried, rows, today) if not recent_fail(s)],\n',
        "after": '    forced = sorted([s for s in due if due_gap(s, tried, rows, today) >= FORCE_OVERDUE],\n',
        "run": ['scripts/grid_queue.py'],
    },
    {
        "why": "★grid の割り当て：コミットしていない記事・ページでも済みにする（★変更がコミットに入らないまま割り当てから外れる★）★",
        "file": 'scripts/grid_queue.py',
        "before": '    d = (dirty or uncommitted)(slug)\n',
        "after": '    d = ""\n',
        "run": ['scripts/grid_queue.py'],
    },
    {
        "why": "★grid の割り当て：表が載っている控えのまま「表にしない」を記録する（★古い表と済みの記録が残る★）★",
        "file": 'scripts/grid_queue.py',
        "before": '    if isinstance(g, dict) and g.get("state") == "HAS":\n',
        "after": '    if False:\n',
        "run": ['scripts/grid_queue.py'],
    },
    {
        "why": "★grid：モードの控えだけ決め直して古い grid が使えなくなった日に「変わった」と控えない（★古い表を外したのに済みのまま★）★",
        "file": 'scripts/mode_apply.py',
        "before": '    if state == "STALE" or gst == "NONE":\n',
        "after": '    if state == "STALE":\n',
        "run": ['scripts/mode_apply.py'],
    },
    {
        "why": "★grid の割り当て：一度済んだ機種を人気枠から入れるとき見直しの上限を見ない（★見直しだけで5件埋まる★）★",
        "file": 'scripts/grid_queue.py',
        "before": '        if (tried.get(s) or {}).get("last_ok_at"):\n',
        "after": '        if False:\n',
        "run": ['scripts/grid_queue.py'],
    },
    {
        "why": "★grid の割り当て：記事に表が残っていても「表にしない」を記録する（★控えを「無い」にして止まると古い表が残る★）★",
        "file": 'scripts/grid_queue.py',
        "before": '    if isinstance(cur, dict):\n',
        "after": '    if False:\n',
        "run": ['scripts/grid_queue.py'],
    },
    # ─── 2026-12-09・液晶ゲーム数／実ゲーム数の書き分け（運営者の指示） ───
    {
        "why": "★新台ランキング：同じ数の天井が液晶と実の両方あるのに決めつけて並べる（★どちらのG数か読者が取り違える★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if len(plus) != 1 or len(counters) != 1 or \"?\" in counters:\n        return out",
        "after": "    if len(plus) != 1 or \"?\" in counters:\n        return out",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★新台ランキング：記事の天井の行が液晶ゲーム数と書いていても表に付けない★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if cn:\n        lab = f\"{_lab_base}（{cn}）\"",
        "after": "    if False:\n        lab = f\"{_lab_base}（{cn}）\"",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★天井の記録の但し書きを2語に限らない（★「液晶G数」「液晶表示」がばらばらに読者へ出る★）★",
        "file": "scripts/confirmed_values.py",
        "before": "        if value.get(\"count_note\") not in _mg_cn.COUNTERS:\n",
        "after": "        if False:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★液晶ゲーム数まで確かめた2AIの天井が、但し書きの無い機械の行に負けて公開の行から消える★",
        "file": "scripts/confirmed_values.py",
        "before": "                        rows[:] = [r for r in rows if not any(r is h for h in _hits)]\n                        _hits = []",
        "after": "                        pass",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★比べるときに「液晶G数」と「液晶ゲーム数」を別物と見る（★同じ天井が2行並ぶ★）★",
        "file": "scripts/confirmed_values.py",
        "before": "    if t in _LCD_SAME:\n        return \"液晶ゲーム数\"\n",
        "after": "    if False and t:\n        return \"液晶ゲーム数\"\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★「内部G数」を実ゲーム数とみなして寄せる（★同じと言える根拠が無いのに別の天井を潰す★）★",
        "before": "REAL_SAME = frozenset({\"実ゲーム数\", \"実G数\", \"実ゲーム\", \"実G\"})\n",
        "after": "REAL_SAME = frozenset({\"実ゲーム数\", \"実G数\", \"実ゲーム\", \"実G\", \"内部G数\"})\n",
        "file": "scripts/mode_grid.py",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★天井の行の「何を数えるか」に液晶ゲーム数を書かない★",
        "file": "scripts/build_new_article.py",
        "before": "    if n and k:\n        return f\"（{n}の{k}を数えます）\"\n",
        "after": "    if n and k:\n        return f\"（{n}を数えます）\"\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★区間が同じ液晶と実の2つの天井を、見出しで見分けない（★同じ見出しが2つ並ぶ★）★",
        "file": "scripts/build_new_article.py",
        "before": "    if all(cs.count(c) == 1 or all(_counter(x) for x, c2 in zip(group, cs) if c2 == c)\n           for c in cs):\n        return [_ceiling_dist(x) for x in group]\n",
        "after": "    if False:\n        return [_ceiling_dist(x) for x in group]\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★天井が1つのとき、基本情報表に液晶ゲーム数を出さない（★ページ上部の表だけ区別が無い★）★",
        "file": "scripts/build_new_article.py",
        "before": "            _ks = f\"（{_k}）\" if _k and _k not in jp else \"\"\n",
        "after": "            _ks = \"\"\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★設定変更後の天井の行に実ゲーム数を出さない★",
        "file": "scripts/build_new_article.py",
        "before": "                body.append(f\"**{_lab}**：{c['games']}G{_ks}{_m}\")\n",
        "after": "                body.append(f\"**{_lab}**：{c['games']}G{_m}\")\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★grid：counter に2語以外を受け取る（★見出しに「液晶G数」など決まっていない語が出る★）★",
        "file": "scripts/mode_grid.py",
        "before": "    if \"counter\" in scope and scope.get(\"counter\") not in COUNTERS:\n",
        "after": "    if False:\n",
        "run": ["scripts/mode_grid.py"],
    },
    {
        "why": "★grid：counter を見出しに出さない（★液晶か実かが読者に分からない★）★",
        "file": "scripts/mode_grid.py",
        "before": "    unit = scope.get(\"counter\") if scope.get(\"counter\") in COUNTERS else \"ゲーム数\"\n",
        "after": "    unit = \"ゲーム数\"\n",
        "run": ["scripts/mode_grid.py"],
    },
    {
        "why": "★新台の点検表：導入前に始めた点検表しか無い新台を、導入後に拾い直さない（★「未公表」のまま残る★）★",
        "file": "scripts/machine_turn.py",
        "before": "            if (start_d is not None and start_d.isoformat() <= today\n",
        "after": "            if (False\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★新台の点検表：点検表の無い新台を出さない（★公開直後に止まった新台が朝にも夜にも拾われない★）★",
        "file": "scripts/machine_turn.py",
        "before": "        if tr is None:\n            if in_win:\n                out.append((rel, m[\"slug\"], \"start\"))\n",
        "after": "        if tr is None:\n            if False:\n                out.append((rel, m[\"slug\"], \"start\"))\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★比べるときのそろえ方を「液晶を含むか」に戻す（★「液晶非連動の実G数」が液晶へ寄り、実の天井を潰す★）★",
        "file": "scripts/confirmed_values.py",
        "before": "    if t in _LCD_SAME:\n        return \"液晶ゲーム数\"\n",
        "after": "    if \"液晶\" in t:\n        return \"液晶ゲーム数\"\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★スルー回数の天井にも液晶ゲーム数の但し書きを受け取る（★「5スルー（液晶ゲーム数を数えます）」が出る★）★",
        "file": "scripts/confirmed_values.py",
        "before": "        if not _kind_ok:\n",
        "after": "        if False:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★機械の行の括弧書きも書き分けとして描く（★2AIが確かめていない液晶／実が読者に出る★）★",
        "file": "scripts/build_new_article.py",
        "before": "    if (c or {}).get(\"_from\") != \"confirmed_values\":\n        return \"\"\n",
        "after": "    if False:\n        return \"\"\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★同じ区間の液晶と実の設定変更後の天井を、見出しで見分けない（★監査36で止まり公開できない★）★",
        "file": "scripts/build_new_article.py",
        "before": "        _rs_d = dict(zip(map(id, _rs_sh), _dists(_rs_sh)))",
        "after": "        _rs_d = dict(zip(map(id, _rs_sh), [_counted_norm(x) for x in _rs_sh]))",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★育成：液晶ゲーム数を書き足しただけの天井の行を「内容が消えた」と止める（★確定値を直しても記事に届かない★）★",
        "file": "scripts/grow_machine.py",
        "before": "            hit = next((n for n in rest if _match(u, [_strip_counter(n)])), None)\n",
        "after": "            hit = None\n",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★新台ランキング：チェッカーの呼び名と記事の行で液晶／実が食い違っても並べる★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if _lab_ws and _lab_ws != {cn}:\n",
        "after": "    if False:\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★新台ランキング：1行に液晶と実の両方があるとき先頭の語を選ぶ★",
        "file": "scripts/build_hub_pages.py",
        "before": "            _cw9 = _ws[0] if len(_ws) == 1 else (\"?\" if _ws else \"\")\n",
        "after": "            _cw9 = _ws[0] if _ws else \"\"\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★新台の点検表：導入後に「未公表」とした項目を確かめ直さない（★新台期間のあいだ空のまま★）★",
        "file": "scripts/machine_turn.py",
        "before": "        if (in_win or (td - start_d).days <= UNPUBLISHED_TAIL_DAYS) and _unpublished_due(tr, td):\n",
        "after": "        if False:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★点検表：足した日の時刻を見ない（★今夜の新台の点検表に counter が求められず、やらなくても朝に残らない★）★",
        "file": "scripts/machine_turn.py",
        "before": "    return str(tr.get(\"started_at\") or tr.get(\"started\") or \"\")\n",
        "after": "    return str(tr.get(\"started\") or \"\")\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★新台ランキング：記事の行の語を、生成器の書く形でなく含むかで読む（★「液晶ゲーム数ではない」を液晶と表に出す★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "                   if any(f in line for f in (f\"の{w}を数えます）\", f\"（{w}を数えます）\", f\"・{w}）\", f\"（{w}）\"))]\n",
        "after": "                   if w in line]\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★恩恵の問いが、記録の口で断られる但し書き（液晶G数）をそのまま案内する★",
        "file": "scripts/ceiling_lookup.py",
        "before": "                v = _cv._detail_norm(\"count_note\", v)\n",
        "after": "                pass\n",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★機械の行がたまたま同じ語を読めていると、2AIの控えに置き換えず記事から但し書きが落ちる★",
        "file": "scripts/confirmed_values.py",
        "before": "                                        and h.get(\"_from\") == \"confirmed_values\"\n",
        "after": "",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★同じ区間で片方の液晶／実が分からないのに見出しを分ける（★600Gが液晶か実か分からないまま重複の検査を通る★）★",
        "file": "scripts/build_new_article.py",
        "before": "    if all(cs.count(c) == 1 or all(_counter(x) for x, c2 in zip(group, cs) if c2 == c)\n",
        "after": "    if all(True or cs.count(c) == 1 or all(_counter(x) for x, c2 in zip(group, cs) if c2 == c)\n",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★新台ランキング：恩恵の欄の「（液晶ゲーム数）」まで天井の数え方として拾う★",
        "file": "scripts/build_hub_pages.py",
        "before": "        line = line.split(\" ／ 恩恵：\", 1)[0]\n",
        "after": "        line = line\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★新台ランキング：チェッカーの呼び名の古い書き方（実G数）を見落とし、液晶と食い違っても並べる★",
        "file": "scripts/build_hub_pages.py",
        "before": "    _lab_ws = _mg.counters_in(lab)",
        "after": "    _lab_ws = {w for w in _mg.COUNTERS if w in lab}",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★液晶／実の但し書きつきで割れた天井を2AIへ聞かない（★片方だけ記録されもう片方が記事から消える★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        if not any(_cl._counter_word(c.get(\"count_note\")) in (\"液晶ゲーム数\", \"実ゲーム数\")\n                   or _cl.counting_note(c.get(\"count_note\")) for c in cands):\n            continue",
        "after": "        if True:\n            continue",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★設定変更後の天井の記録の案内に但し書きを付けない（★液晶と実の2件が同じ値になり1件に減る★）★",
        "file": "scripts/add_machine_run.py",
        "before": "            rc += f\"／count_note={rec['count_note']}\" if rec.get(\"count_note\") else \"\"\n",
        "after": "            rc += \"\"\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★未公表の確かめ直しを、項目の記録日でなく点検表の開始日から数える（★記録したその日に出る★）★",
        "file": "scripts/machine_turn.py",
        "before": "                at = _dt.date.fromisoformat(str(v.get(\"at\") or \"\")[:10])\n",
        "after": "                at = _dt.date.fromisoformat(str(tr.get(\"started\") or \"\")[:10])\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★新台期間の末尾で「未公表」とした項目を、期間を過ぎたら確かめ直さない★",
        "file": "scripts/machine_turn.py",
        "before": "        if (in_win or (td - start_d).days <= UNPUBLISHED_TAIL_DAYS) and _unpublished_due(tr, td):\n",
        "after": "        if in_win and _unpublished_due(tr, td):\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★新台ランキング：記事の行の区間（通常時）がチェッカーの欄（AT間）と違っても液晶を付けて並べる★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if cn and any(sg != _lab_base for sg in segs):\n",
        "after": "    if False:\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★呼び名を全角のままで探す（★「実Ｇ数」を見落とし液晶と食い違っても並べる★）★",
        "file": "scripts/mode_grid.py",
        "before": "    s = \"\".join(_ud.normalize(\"NFKC\", str(text or \"\")).split())    # ★全角のＧもそろえる★",
        "after": "    s = \"\".join(str(text or \"\").split())    # ★全角のＧもそろえる★",
        "run": ["scripts/mode_grid.py"],
    },
    {
        "why": "★区間のある行と無い行が混ざるのに液晶／実で見出しを分ける（★監査36を通る★）★",
        "file": "scripts/build_new_article.py",
        "before": "    if any(cs) and not all(cs):\n        return cs",
        "after": "    if False:\n        return cs",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★設定変更後の天井の括弧の但し書き（液晶G数・実G数）を捨てる★",
        "file": "scripts/ceiling_lookup.py",
        "before": "                             count_note=_count_note_of(am.group(\"note\")),   # ★2語の別名だけ残す★（エージェントの指摘＝「(目安)」で票が割れた）\n",
        "after": "",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★液晶の天井を採ったとき、実の天井（1出典）を2AIへ聞かない★",
        "file": "scripts/ceiling_lookup.py",
        "before": "            if _diff:\n                need_third.append({",
        "after": "            if False:\n                need_third.append({",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★但し書きの無い票を寄せるとき、その票の読んだ先（URL）を捨てる★",
        "file": "scripts/ceiling_lookup.py",
        "before": "                v[\"urls\"] = set(v.get(\"urls\") or ()) | set(other.get(\"urls\") or ())",
        "after": "                v[\"urls\"] = set(v.get(\"urls\") or ())",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★未公表の確かめ直しで、7日たっていない項目まで記録の無い状態へ戻す★",
        "file": "scripts/machine_turn.py",
        "before": "            if at is None or (td - at).days >= UNPUBLISHED_RECHECK_DAYS:\n                tr.setdefault(",
        "after": "            if True:\n                tr.setdefault(",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★未公表の確かめ直しで、項目を記録の無い状態へ戻さない（★古い点検表なので --done が断る★）★",
        "file": "scripts/machine_turn.py",
        "before": "                del tr[\"items\"][k]\n",
        "after": "",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★新台ランキング：区間を部分一致で照合する（★上位AT間の欄にAT間の天井を出す★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if cn and any(sg != _lab_base for sg in segs):\n",
        "after": "    if cn and any(sg not in _lab_base for sg in segs):\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★新台ランキング：見出しの区間が2つ（AT間・有利区間）だと区間を取り出せず照合しない★",
        "file": "scripts/build_hub_pages.py",
        "before": "r\"（([^（）]+)・%s）|",
        "after": "r\"（([^（）・]+)・%s）|",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★新台ランキング：呼び名の古い書き方（実Ｇ数）を表にそのまま出す★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if cn:\n        lab = f\"{_lab_base}（{cn}）\" if _lab_base else f\"{cn}\"",
        "after": "    if cn and not _lab_ws:\n        lab = f\"{_lab_base}（{cn}）\" if _lab_base else f\"{cn}\"",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★設定変更後の天井：区間のある行と無い行が混ざるのに見出しを分ける（★監査36を通る★）★",
        "file": "scripts/build_new_article.py",
        "before": "        if not (all(_rs_v) and len(set(_rs_v)) == len(_rs_v)):\n            _rs_d = {}",
        "after": "        if False:\n            _rs_d = {}",
        "run": ["scripts/build_new_article.py"],
    },
    {
        "why": "★新台の点検表：導入前に始めた点検表で、未公表の確かめ直しを start より先にする（★翌晩 start で済ませた記録が消える★）★",
        "file": "scripts/machine_turn.py",
        "before": "                out.append((rel, m[\"slug\"], \"start\"))\n            continue\n        # ★★導入後に始めた点検表",
        "after": "                out.append((rel, m[\"slug\"], \"reopen\" if _unpublished_due(tr, td) else \"start\"))\n            continue\n        # ★★導入後に始めた点検表",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★新台ランキング：呼び名の括弧を、2語の別名でなくても語を含めば外す（★有利区間の条件が落ちる★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "                       lambda mm: \"\" if _mg.counter_alias(mm.group(1)) else mm.group(0), lab).strip()",
        "after": "                       lambda mm: \"\" if _mg.counters_in(mm.group(1)) else mm.group(0), lab).strip()",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★新台ランキング：記事の行に区間が無いのに、チェッカーの欄の区間を付けて並べる★",
        "file": "scripts/build_hub_pages.py",
        "before": "                if not _found:\n                    _segs9.add(\"\")",
        "after": "                if False:\n                    _segs9.add(\"\")",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★票の鍵で液晶／実の別名をそろえない（★液晶G数と液晶ゲーム数が別の票になり2出典を取りこぼす★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    return _key_of({**c, \"count_note\": _counter_word(c.get(\"count_note\")) or c.get(\"count_note\")})",
        "after": "    return _key_of(c)",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★新台の点検表：導入前に始めた点検表に、導入前でも未公表の確かめ直しを出す★",
        "file": "scripts/machine_turn.py",
        "before": "        if start_d is None or str(tr[\"started\"]) < start_d.isoformat():\n",
        "after": "        if start_d is not None and str(tr[\"started\"]) < start_d.isoformat() <= today:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★答え済みの判定で前の版の項目名を見ない（★答え済みの設定変更後の天井を聞き直し、見出しが2行になる★）★",
        "file": "scripts/add_machine_run.py",
        "before": "                                            for f9 in (mb.get(\"old_fields\") or []) if _olds[f9] == 1\n",
        "after": "                                            for f9 in [] if _olds[f9] == 1\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★前の版の項目名（但し書きなしの指紋）を候補に入れない★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    if sample.get(\"count_note\"):\n        v = ceiling_field({k: x for k, x in sample.items() if k != \"count_note\"})\n        if v not in out:\n            out.append(v)\n",
        "after": "    if sample.get(\"count_note\"):\n        pass\n",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★項目名の指紋を但し書きをそろえた鍵で作る（★液晶G数で案内した前の名前が変わり、答え済みを聞き直す★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    sig = hashlib.sha1(_key_raw(sample).encode(\"utf-8\")).hexdigest()[:6]",
        "after": "    sig = hashlib.sha1(_key(sample).encode(\"utf-8\")).hexdigest()[:6]",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★割れた天井の問いで、候補ごとの項目名を案内しない（★区間の違う記録が上書きし合う★）★",
        "file": "scripts/add_machine_run.py",
        "before": "                         f\"・記録するときの項目名＝{c.get('field') or '（無し＝この候補は記録しない）'}）\")",
        "after": "                         \"）\")",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★新台の点検表：導入日が月までなのに導入済みと決める★",
        "file": "scripts/machine_turn.py",
        "before": "        if _prec != \"day\":\n            start_d = None",
        "after": "        if False:\n            start_d = None",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★--reopen-unpublished が一覧と同じ判定を通さない（★導入前・期間後の点検表まで戻す★）★",
        "file": "scripts/machine_turn.py",
        "before": "    if (slug, \"reopen\") not in new_unstarted_actions(rows, today, path):\n",
        "after": "    if False:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★育成：天井の行でない文（CZ）の液晶／実の書き足しまで許す★",
        "file": "scripts/grow_machine.py",
        "before": "    if not _ok:\n        return u\n",
        "after": "",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★前の名前を2つの問いが共有していても答え済みと見る（★液晶と実の問いがどちらも消える★）★",
        "file": "scripts/add_machine_run.py",
        "before": "                                            for f9 in (mb.get(\"old_fields\") or []) if _olds[f9] == 1\n",
        "after": "                                            for f9 in (mb.get(\"old_fields\") or []) if True\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★票の出典ごとの原文から作った項目名を覚えない（★出典の順番で答え済みを聞き直す★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "            votes[k][\"fields\"].update(ceiling_field_aliases(c))   # ★但し書きなしの前の名前は入れない★（review382 の1）\n",
        "after": "",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★新台ランキング：呼び名全体が数え方だけ（液晶ゲーム数）を区間として残す（★手順書どおりでも並ばない★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if _mg.counter_alias(_lab_base):\n        _lab_base = \"\"",
        "after": "    if False:\n        _lab_base = \"\"",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★割れた天井の問いを、候補が全部記録済みでも出す★",
        "file": "scripts/add_machine_run.py",
        "before": "        if all(_settled(c) for c in cands):\n            continue",
        "after": "        if False:\n            continue",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★育成：文中に「天井」があるだけで液晶／実の書き足しを許す★",
        "file": "scripts/grow_machine.py",
        "before": "        _ok = len(u) > 2 and isinstance(u[2], str) and bool(re.match(r\"^\\*\\*[^*]*天井[^*]*\\*\\*[：:]\", u[2]))",
        "after": "        _ok = len(u) > 2 and isinstance(u[2], str) and \"天井\" in u[2]",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★答え済みの照合で、ほかの問いの今の名前と同じ前の名前を使う（★液晶の問いまで消える★）★",
        "file": "scripts/add_machine_run.py",
        "before": "                                            and benefit_target_field({**mb, \"field\": f9}) not in _curs]",
        "after": "                                            ]",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★割れた天井の問いで、読み違いと控えた候補を答え済みと見ない（★翌晩また聞く★）★",
        "file": "scripts/add_machine_run.py",
        "before": "            if bool((names - {c.get(\"noteless_field\")}) & set(done)) or _dismissed_ok(names, c.get(\"urls\"), dismissed or {}):",
        "after": "            if bool((names - {c.get(\"noteless_field\")}) & set(done)):",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★割れた天井の候補に、出典ごとの原文の項目名を渡さない（★出典の順番で答え済みを聞き直す★）★",
        "file": "scripts/add_machine_run.py",
        "before": "            names = {c.get(\"field\")} | {f9 for f9 in (c.get(\"old_fields\") or [])\n",
        "after": "            names = {c.get(\"field\")} | {f9 for f9 in []\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★育成：天井の行の恩恵の欄まで液晶／実を外して比べる★",
        "file": "scripts/grow_machine.py",
        "before": "        x, _sep, _tail = x.partition(\" ／ 恩恵：\")",
        "after": "        _sep, _tail = \"\", \"\"",
        "run": ["scripts/grow_machine.py"],
    },
    {
        "why": "★ページ内の重複判定で液晶／実を見ない（★同じページの液晶600Gと実600Gの片方が消える★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "               _counter_word(c.get(\"count_note\")))",
        "after": "               \"\")",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★採った天井に読んだ先を残さない（★読み違いと控えても材料から外れない★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "            c[\"_urls\"] = sorted(agreed[0][1].get(\"urls\") or ())\n",
        "after": "",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★読み違いの控えを、控えた後に増えた読んだ先にも効かせる★",
        "file": "scripts/add_machine_run.py",
        "before": "    return any(f in dismissed and bool(us) and us <= set(dismissed[f] or ()) for f in names)",
        "after": "    return any(f in dismissed for f in names)",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★割れた天井の問いで、候補どうしが共有する前の名前の記録1件で答え済みにする★",
        "file": "scripts/add_machine_run.py",
        "before": "                                         if _old_n[f9] == 1 and f9 not in _cur_n}",
        "after": "                                         }",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★読み違いと控えた天井を材料から外さない（★見出しが重なり書き込みが止まる★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        if names and _dismissed_ok(names, c.get(\"_urls\"), dismissed):\n            out.append(sorted(names)[0])\n            continue\n",
        "after": "",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★票の項目名の候補に、但し書きなしの前の名前を入れる（★その読み違いの控えで液晶600Gまで材料から消える★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "            votes[k][\"fields\"].update(ceiling_field_aliases(c))",
        "after": "            votes[k][\"fields\"].update(ceiling_field_variants(c))",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★同じ数え方の別名（液晶G数・液晶ゲーム数）の名前を候補に入れない（★出典が書き方を直すだけで記録済みを聞き直す★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    for al in sorted(same):\n",
        "after": "    for al in []:\n",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★新台ランキング：呼び名の語の行に絞らない（★液晶と実が同じG数だと並ばない★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "    if len(_lab_ws) == 1 and _hit9:\n",
        "after": "    if False:\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★新台の点検表：導入日が遅れて確定し新台期間を過ぎたら、未公表があっても拾わない★",
        "file": "scripts/machine_turn.py",
        "before": "                    and (in_win or ((td - start_d).days <= UNPUBLISHED_TAIL_DAYS and _has_unpublished(tr)))):\n",
        "after": "                    and in_win):\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★「天井条件」の表と並びの値の括弧（液晶G数・実G数）を捨てる（★液晶と実の天井が2出典の一致になる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    return \"\".join(unicodedata.normalize(\"NFKC\", str(note or \"\")).split())\n\n\ndef counting_note",
        "after": "    return \"\"\n\n\ndef counting_note",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★項目名の指紋で但し書きの空白をそろえない（★「液晶 G数」で記録した天井を聞き直す★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "        c = {**c, \"count_note\": \"\".join(unicodedata.normalize(\"NFKC\", str(c.get(\"count_note\"))).split())}\n",
        "after": "        pass\n",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★新台ランキング：呼び名の語の行に絞るとき区間を見ない（★別区間の同じG数の行で並ばない★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "    _hit9 = [r9 for r9 in _rows9 if r9[1] in _lab_ws and r9[2] <= {_lab_base}]\n",
        "after": "    _hit9 = [r9 for r9 in _rows9 if r9[1] in _lab_ws]\n",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★新台の点検表：土台の項目を戻しても根拠3欄（derived）を戻さない（★表を直して未確認でもそろう★）★",
        "file": "scripts/machine_turn.py",
        "before": "    if set(out) & DERIVED_BASIS_ITEMS and \"derived\" in (tr.get(\"items\") or {}):\n",
        "after": "    if False:\n",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★数え方の但し書きの見分けを名簿の書き方だけに狭める（★液晶上のゲーム数が空になり、反対の数え方の票へ寄せられて2出典の一致になる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '    return "".join(unicodedata.normalize("NFKC", str(note or "")).split())\n\n\ndef counting_note',
        "after": '    s9 = "".join(unicodedata.normalize("NFKC", str(note or "")).split())\n    return s9 if re.search(r"液晶|実(?:G|ゲーム)|内部|G数|ゲーム", s9) else ""\n\n\ndef counting_note',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★片方だけ但し書きのある票へ寄せるとき+αを引き継がない（★+αが落ちる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "                v[\"plus_alpha\"] = v.get(\"plus_alpha\") or other.get(\"plus_alpha\")",
        "after": "                pass",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★新台の点検表：液晶／実の項目（counter）を根拠3欄の土台に数えない★",
        "file": "scripts/machine_turn.py",
        "before": "\"grid\", \"counter\"})",
        "after": "\"grid\"})",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★新台ランキング：絞り込むとき、同じ区間で液晶／実が決まらない行を捨てる（★矛盾が見えなくなる★）★",
        "file": "scripts/build_hub_pages.py",
        "before": "        _rows9 = _hit9 + [r9 for r9 in _rows9 if r9[1] == \"?\" and r9[2] & {_lab_base}]",
        "after": "        _rows9 = _hit9",
        "run": ["scripts/build_hub_pages.py"],
    },
    {
        "why": "★恩恵の無い天井で、片方だけ但し書きのある票を寄せない（★同じ天井の問いが2つに割れ、記録しても片方が残る★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    if _nob:\n        votes = {**{k: v for k, v in votes.items() if k not in _nob}, **_merge_unqualified(_nob)}\n",
        "after": "",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★候補が1つだけ（1出典）の保留も液晶／実の問いにする（★答えようのない問いが毎晩出る★）★",
        "file": "scripts/add_machine_run.py",
        "before": "        if len(cands) < 2 and not any(c.get(\"noteless_field\") for c in cands):\n",
        "after": "        if False:\n",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★新台の点検表：理由の先頭の BOM を残す（★「未公表」と読めず確かめ直しが来ない★）★",
        "file": "scripts/machine_turn.py",
        "before": "\"note\": str(note or \"\").lstrip(\"\\ufeff\").strip()[:300]}",
        "after": "\"note\": str(note or \"\").strip()[:300]}",
        "run": ["scripts/machine_turn.py"],
    },
    {
        "why": "★新台の点検表：朝一・リセットを見る項目（values）を根拠3欄の土台に数えない★",
        "file": "scripts/machine_turn.py",
        "before": "frozenset({\"ceiling\", \"values\", \"checker\"",
        "after": "frozenset({\"ceiling\", \"checker\"",
        "run": ["scripts/machine_turn.py"],
    },
    # ─── 2026-12-10・パチ7のおすすめ欄と広告の枠（新台タスクの自己修正） ─────────
    {
        "why": "★パチ7のおすすめ記事の欄（recBox）を落とさない"
               "（★取るたびに読む文字の指紋が変わり、2AIの「材料に使う」の控えが失効する★）★",
        "file": "assets/data/directory-catalogs.json",
        "before": '"class": "recBox"',
        "after": '"class": "notRecBox"',
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "★パチ7の上の広告の枠（primaryTopBanner）を落とさない"
               "（★出たり出なかったりして読む文字の指紋が変わる★）★",
        "file": "assets/data/directory-catalogs.json",
        "before": '"class": "primaryTopBanner"',
        "after": '"class": "notPrimaryTopBanner"',
        "run": ["scripts/user_area.py"],
    },
    # ─── 2026-12-12・液晶／実ゲーム数の読み取り（Codex review386〜388） ─────────
    {
        "why": "★設定変更後の天井で、数のあとの「から」を許す"
               "（★「600Gから大幅に短縮」で短縮前の600Gを天井にする★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '    if body[m.end():].strip():',
        "after": '    if False:',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★設定変更後の天井で、数が2つ以上あっても最初の数を採る"
               "（★「600Gから500Gに短縮」で短縮前の600Gを採る／「500G＋前兆32G」で数を推し量る★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    if len(ms) == 1:\n        m = ms[0]\n",
        "after": "    if len(ms) >= 1:\n        m = ms[0]\n",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★設定変更後の天井で、数が2つ以上あれば最後の数を採る（★「100G浅くなり、500Gに短縮」で数を推し量る★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": "    else:\n        return None\n    # ★数の前に書いてよいのは",
        "after": "    else:\n        m = ms[-1] if ms else None\n        if m is None:\n            return None\n    # ★数の前に書いてよいのは",
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★設定変更後の天井で「◯Gから、△G」の読点を許さない（★短縮後の500Gが採れない★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": 'r"\\s*から[、,\\s]*"',
        "after": 'r"\\s*から"',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★設定変更後の天井の文が、後ろの別の条件（上位STなど）をまたいでよい"
               "（★後ろの条件の天井が読めなくなる／前の条件のものにされる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '    r"は(?P<body>(?:(?!設定変更|上位ST|上位AT|有利区間リセット)[^。]){0,40}?)に短縮")',
        "after": '    r"は(?P<body>[^。]{0,40}?)に短縮")',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★短縮の文の条件語の並びが「は」をまたいでよい（★後ろの条件（上位ST）の値を前の条件（設定変更）にも付ける★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '    r"(?:\\s*(?:や|・|、|,|と|及び|および|または|又は)\\s*(?:設定変更(?:後|時)|(?:上位ST|上位AT|有利区間リセット)後))*)[\\s、,]*"\n',
        "after": '    r"[^。]{0,12}?)"\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★短縮の文の数を2〜5桁だけ数える（★「前兆5G」を数え落とし、「1,500G」の500Gを拾う★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": r'_AFTER_AMOUNT = re.compile(r"(?<![\d,.])(?P<amount>\d{1,3}(?:,\d{3})+|\d+)\s*G',
        "after": r'_AFTER_AMOUNT = re.compile(r"(?P<amount>\d{2,5})\s*G',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★採った天井と但し書きの違う候補を、2語の別名のときだけ問いにする（★「実消化ベース」の800Gが others に残り誰にも聞かれない★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '                     and (counting_note(v["sample"].get("count_note")) or bool(_cn_a))\n',
        "after": '                     and _counter_word(v["sample"].get("count_note")) in ("液晶ゲーム数", "実ゲーム数")\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★短縮の文の条件語の並びが数字をまたいでよい（★「設定変更後600G、上位ST後は400G」の400Gを設定変更後にも付ける★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '    r"(?:\\s*(?:や|・|、|,|と|及び|および|または|又は)\\s*(?:設定変更(?:後|時)|(?:上位ST|上位AT|有利区間リセット)後))*)[\\s、,]*"\n',
        "after": '    r"[^。は]{0,12}?)"\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★採った側だけに但し書きがあるときは問いにしない（★但し書きなしの800Gが others に残り誰にも聞かれない★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '                     and (counting_note(v["sample"].get("count_note")) or bool(_cn_a))\n',
        "after": '                     and counting_note(v["sample"].get("count_note"))\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★2語の別名でない但し書きの候補に、前の版の名前（但し書きなし）を含めない（★前の版で読み違いと控えた天井が戻る★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '    if sample.get("count_note") and not cw in ("液晶ゲーム数", "実ゲーム数"):\n',
        "after": '    if False:\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★短縮の文で、数の前の言葉を見ない（★「待ち時間が32Gに短縮」の32Gを設定変更後の天井として2AIへ案内する★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '    if not _AFTER_LEAD.fullmatch(body[:ms[0].start()]):\n',
        "after": '    if False:\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★短縮の文の数の前に読点を許さない（★「設定変更後は、天井が500Gに短縮」の500Gが落ちる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '_AFTER_LEAD = re.compile(r"[\\s、,]*(?:',
        "after": '_AFTER_LEAD = re.compile(r"\\s*(?:',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★条件語のあいだに何でも挟んでよい（★「設定変更後を除き、上位ST後は」の上位ST後の値を設定変更後にも付ける★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '    r"(?:\\s*(?:や|・|、|,|と|及び|および|または|又は)\\s*(?:設定変更(?:後|時)|(?:上位ST|上位AT|有利区間リセット)後))*)[\\s、,]*"\n',
        "after": '    r"[^。は\\d]{0,12}?)"\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★短縮の文の手前の同じ区切りにある別の条件語を見ない（★「設定変更後かつ上位ST後は」の値を上位ST後だけに付ける★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '        if any(e in _pre for e in _AFTER_EVENTS):\n',
        "after": '        if False:\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★問いの答え済みの判定で、重なった前の名前の控えを見ない（★材料から外した天井を2AIに聞き直す★）★",
        "file": "scripts/add_machine_run.py",
        "before": '                if _old_n[f9] < 2 or f9 in _cur_n:\n',
        "after": '                if True:\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★問いの答え済みの判定で、重なった前の名前の控えをほかの候補も収まるときにまで効かせる（★別の候補の控えで問いが消える★）★",
        "file": "scripts/add_machine_run.py",
        "before": '                        and not any(_dismissed_ok({f9}, o9, dismissed or {}) for o9 in others)):\n',
        "after": '                        and True):\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★割れた天井の問いの候補に確度を添えない（★「AT濃厚」と「AT確定」を2AIが見分けられない★）★",
        "file": "scripts/add_machine_run.py",
        "before": '            _ex = "".join(f"・{jp}＝{c.get(k)}" for k, jp in (("certainty", "確度"), ("mode", "モード"), ("after_event", "条件"))\n',
        "after": '            _ex = "".join(f"・{jp}＝{c.get(k)}" for k, jp in (("mode", "モード"), ("after_event", "条件"))\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★但し書きが2語でない天井も機械が採る（★「AT間600G（設定変更時のみ）」を条件を外した600Gとして記事に入れる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '        if len(agreed) == 1 and kind not in _ambiguous and not _held_note and not _held_other:\n',
        "after": '        if len(agreed) == 1 and kind not in _ambiguous and not _held_other:\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★短縮の文で、手前の文が接続語で終わるのを見ない（★「設定変更後で、かつ、上位ST後は」の値を上位ST後だけに付ける★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '        if re.search(r"(?:かつ|且つ|および|及び|ならびに|並びに)[\\s、,]*$", t[:m.start()].rsplit("。", 1)[-1]):\n',
        "after": '        if False:\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★短縮の文の条件語のあとの「後・時」を省いてよい（★「上位STは40Gから20Gに短縮」の20Gを上位ST後の天井として2AIへ案内する★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '    r"(?P<events>(?:設定変更(?:後|時)|(?:上位ST|上位AT|有利区間リセット)後)"\n',
        "after": '    r"(?P<events>(?:設定変更(?:後|時)?|(?:上位ST|上位AT|有利区間リセット)(?:後|時)?)"\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★保留の天井の問いで、適用の条件なら設定変更後の天井として記録するよう案内しない（★条件を書き足した ceiling の記録が、記事では条件なしの天井として出る★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '                        + (CONDITION_NOTE_HINT if any(counting_note(v["sample"].get("count_note"))\n',
        "after": '                        + ("" if any(counting_note(v["sample"].get("count_note"))\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★割れた天井の問いに、但し書きが適用の条件なら reset#… で記録して ceiling の候補を控える案内を添えない（★条件の消えた天井が記事に出る・答えても翌晩また聞かれる★）★",
        "file": "scripts/add_machine_run.py",
        "before": '            + ("／" + _cl.CONDITION_NOTE_HINT\n',
        "after": '            + ("／"\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★但し書きなしの前の名前の記録で、但し書きのある候補を答え済みにする（★条件の付いた天井を2AIが見直さない★）★",
        "file": "scripts/add_machine_run.py",
        "before": '            if bool((names - {c.get("noteless_field")}) & set(done)) or _dismissed_ok(names, c.get("urls"), dismissed or {}):\n',
        "after": '            if bool(names & set(done)) or _dismissed_ok(names, c.get("urls"), dismissed or {}):\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★条件つきの天井の案内から「条件つきの候補を控える」を落とす（★reset#… に記録しても翌晩また聞かれる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '                       "どちらの場合も★条件つきの候補は ceiling_dismiss.py --apply で控えてください★（控えないと翌晩また聞かれます）。"\n',
        "after": '                       ""\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★条件つきの天井の案内から「ほかにも条件が付く天井は記録しない」を落とす（★モードA限定の天井が設定変更後全般の天井として記事に出る★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '                       "★モード・上位STなど、設定変更後のほかにも条件が付く天井は、どの項目にも記録しないでください★"\n',
        "after": '                       ""\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★条件つきの天井の案内から「通常の天井は ceiling で記録する」を落とす（★採った天井が未回答のまま、同じ問いが毎晩出る★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '                       "★通常の天井の候補（機械が採った天井を含む）は ceiling の項目名で記録してください★（記録しないと答え済みになりません）"\n',
        "after": '                       ""\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★恩恵の問いで、2語でない但し書きのほかの条件の案内を添えない（★モードA限定の天井を設定変更後全般の天井として記録させる★）★",
        "file": "scripts/add_machine_run.py",
        "before": '               if _cl.counting_note(_cn9) and _cl._counter_word(_cn9) not in ("液晶ゲーム数", "実ゲーム数") else "")\n',
        "after": '               if False else "")\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★2語でない但し書きの候補が1つだけなら問いにしない（★但し書きなしの前の記録が条件なしの天井として記事に残る★）★",
        "file": "scripts/add_machine_run.py",
        "before": '        if len(cands) < 2 and not any(c.get("noteless_field") for c in cands):\n',
        "after": '        if len(cands) < 2:\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★恩恵の分からない天井の行に原文の但し書きを渡さない（★「500G（モードAのみ）」を設定変更後全般の天井として記録させる★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '            "count_note": s.get("count_note") or "",\n',
        "after": '',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★「に短縮」のあとが肯定の形かを見ない（★「短縮されない」の数を設定変更後の天井として2AIへ案内する★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '        if not re.match(r"(?:されます|されました|される|された|します|しました|する|した)?[）)\\s]*(?:。|$)", t[m.end():]):\n',
        "after": '        if False:\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★「に短縮」のあとを、区切り（読点・空白）までしか見ない（★「短縮、ただしモードAのみ」「短縮 されない」の数を2AIへ案内する★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '        if not re.match(r"(?:されます|されました|される|された|します|しました|する|した)?[）)\\s]*(?:。|$)", t[m.end():]):\n',
        "after": '        if not re.match(r"(?:されます|されました|される|された|します|しました|する|した)?(?:[。、,）)\\s]|$)", t[m.end():]):\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★上位STにも「時」を認める（★「上位ST時は40Gから20Gに短縮」の上位STの長さを天井として2AIへ案内する★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '    r"(?P<events>(?:設定変更(?:後|時)|(?:上位ST|上位AT|有利区間リセット)後)"\n',
        "after": '    r"(?P<events>(?:設定変更(?:後|時)|(?:上位ST|上位AT|有利区間リセット)(?:後|時))"\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★短縮前の数の2語でない但し書きを見ない（★「1,500G（モードAの天井）から1,000G」の限定を落として案内する★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '        if ms[0].group("note") and _counter_word(_count_note_of(ms[0].group("note"))) not in ("液晶ゲーム数", "実ゲーム数"):\n',
        "after": '        if False:\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★条件つきの天井に原文の1文を控えない（★手前の限定〈モードA限定で〉を2AIが読めない★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '                                      + _sentence_at(t, m.start())[:240]))\n',
        "after": '                                      + ""))\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★恩恵の問いに原文の1文を添えない（★手前の限定〈モードA限定で〉を2AIが読めない★）★",
        "file": "scripts/add_machine_run.py",
        "before": '        if mb.get("sentence"):\n',
        "after": '        if False:\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★反対票を、2語でない但し書きを外して束ね直さない（★書き方の違いで反対票が割れ、2票の600Gが記事に入る★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '            s2["count_note"] = ""\n',
        "after": '            pass\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★束ね直した反対票を、但し書きなしの票の寄せ方なしで数える（★「800G（目安）」と「800G（液晶G数）」が割れ、600Gが記事に入る★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '    _alt = _merge_unqualified(_alt)\n',
        "after": '',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★同じ天井の書き方違いの候補の片づけ方を問いに書かない（★片方を記録しても、もう片方が毎晩聞き直される★）★",
        "file": "scripts/add_machine_run.py",
        "before": '            "／★値が同じで但し書きの書き方だけが違う候補（同じ天井）なら★、1つを記録し、残りの候補の項目名は ceiling_dismiss.py --apply で控えてください"\n',
        "after": '            ""\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★条件つきの天井の原文に1つ前の文を添えない（★「CZの継続ゲーム数について。」の話題を2AIが読めない★）★",
        "file": "scripts/ceiling_lookup.py",
        "before": '                                       if t.rfind("。", 0, m.start()) > 0 else "")[-120:]\n',
        "after": '                                       if False else "")[-120:]\n',
        "run": ["scripts/ceiling_lookup.py"],
    },
    {
        "why": "★恩恵の問いの読み違いの控えを、共有する前の名前で照合しない（★但し書きの書き方で分かれた問いが、前の控えがあるのに毎晩聞き直される★）★",
        "file": "scripts/add_machine_run.py",
        "before": '        fs_all = fs + [benefit_target_field({**mb, "field": f9}) for f9 in (mb.get("old_fields") or [])]\n',
        "after": '        fs_all = fs\n',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★割れた天井の問いの候補に恩恵を添えない（★恩恵だけ違う2候補を2AIが見分けられない★）★",
        "file": "scripts/add_machine_run.py",
        "before": "・恩恵＝{c.get('benefit') or 'なし'}",
        "after": "",
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★名簿に無い数え方の但し書きで割れた天井を問いにしない（★原文のまま残して割れた天井が、誰にも聞かれずに残る★）★",
        "file": "scripts/add_machine_run.py",
        "before": '                   or _cl.counting_note(c.get("count_note")) for c in cands):',
        "after": '                   for c in cands):',
        "run": ["scripts/add_machine_run.py"],
    },
    {
        "why": "★確定値：item_values で、確率（1/976.4）の後ろに空白をはさんだ英字の語（CZ確率）を単位と読んで断る（★2AIが正しいと決めた表の最後の値を記録できない＝dmm_5095 のアイルー福引★）★",
        "file": "scripts/confirmed_values.py",
        "before": "                if not _prob_then_word(f1, q[mo.end():], q[:mo.start()]):\n",
        "after": "                if True:\n",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values の確率の例外で、決めた見出しの形（CZ確率など）以外の英字（1/300 G〜1/600 G・1/300 pt/G・1/300 ptです）まで単位の見張りから外す（★範囲の片側・式の一部・単位を落とした値を受け取る★）★",
        "file": "scripts/confirmed_values.py",
        "before": '        and bool(_re.match(r"\\s+(?:CZ|AT|ART|ST|BIG|REG|BB|RB)確率", rest)) \\\n',
        "after": '        and bool(_re.match(r"\\s+[A-Za-z]", rest)) \\\n',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values の確率の例外で、見出しの語のあとの「確率」を求めない（★1/300 AT中 の AT を単位と見ないまま受け取る★）★",
        "file": "scripts/confirmed_values.py",
        "before": '        and bool(_re.match(r"\\s+(?:CZ|AT|ART|ST|BIG|REG|BB|RB)確率", rest)) \\\n',
        "after": '        and bool(_re.match(r"\\s+(?:CZ|AT|ART|ST|BIG|REG|BB|RB)", rest)) \\\n',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values の確率の例外で、値の前の「約」を見ない（★約1/300 の約を落とした 1/300 を受け取る★）★",
        "file": "scripts/confirmed_values.py",
        "before": '        and not _re.search(r"約\\s*$", before)\n',
        "after": '        and True\n',
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★確定値：item_values の確率の例外で、分子が1でない値・形の崩れた分母（2/976.4・1/0）まで単位の見張りから外す★",
        "file": "scripts/confirmed_values.py",
        "before": '    return bool(_re.fullmatch(r"1/(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+|[1-9][0-9]*)(?:\\.[0-9]+)?", f1)) \\\n',
        "after": '    return bool(_re.fullmatch(r"[0-9]+/[0-9][0-9.,]*", f1)) \\\n',
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-12-19・配列の札（[きっかけ, 示唆]）を記事直しの道具で直す（朝の更新タスクの自己修正） ─────────
    {
        "why": "★記事直し：配列の札（[きっかけ, 示唆]）を読まない"
               "（★where=settei でも「実データに無い行」で断られ、出典と違う札を直せない★）★",
        "file": "scripts/decide_now.py",
        "before": "        return [(i, row[i]) for i in range(min(len(row), 2)) if isinstance(row[i], str)]\n",
        "after": "        return []\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★記事直し：配列の札の一部だけの置き換えを受ける"
               "（★検査が一文で切れ、セルの残りの数字が検査から外れる★）★",
        "file": "scripts/decide_now.py",
        "before": "                        if not exact and isinstance(row, dict) and before and v.count(before) == 1:\n",
        "after": "                        if not exact and before and v.count(before) == 1:\n",
        "run": ["scripts/decide_now.py"],
    },
    {
        "why": "★記事直し：replace の after に辞書を受ける"
               "（★{text, badge} を渡すと強さの印の決まりを抜けて書ける★）★",
        "file": "scripts/decide_now.py",
        "before": "        if a[\"op\"] == \"replace\" and not (isinstance(a.get(\"before\"), str) and isinstance(a.get(\"after\"), str)):\n",
        "after": "        if False:\n",
        "run": ["scripts/decide_now.py"],
    },
    # ─── 2026-12-20・出典を足した（運営者「DMMにこだわる必要はない・大手サイトであればいい」） ───
    {
        "why": "★出典だけのサイト（SOURCE_ONLY）の投稿欄の決まりを読まない"
               "（★フリック7の問い合わせフォームが落ちず、記録したページが見張りで止まる★）★",
        "file": "scripts/user_area.py",
        "before": "                                                               \"SOURCE_ONLY\"):",
        "after": "                                                               \"OFF_REFUSED\"):",
        "run": ["scripts/user_area.py"],
    },
    {
        "why": "★証拠を取る入口（claim_collect）で通信の名簿を見ない"
               "（★発行者を登録しただけで、名簿が禁じた道筋〈/api・/logout〉や名簿に無い先へ取りに行ける★）★",
        "file": "scripts/claim_collect.py",
        "before": "    if not _pol_ok:\n        raise CollectError(f\"通信の名簿が通しません: {_pol_why}\")\n",
        "after": "    if False:\n        raise CollectError(f\"通信の名簿が通しません: {_pol_why}\")\n",
        "run": ["scripts/claim_collect.py"],
    },
    {
        "why": "★同じ発行者の控えの2ページ目で1ページ目を上書きする"
               "（★DMMの機種ページと特集ページを両方控えると、後が読めないとき使える出典が0件になる★）★",
        "file": "scripts/collect_evidence.py",
        "before": "                if where in got:\n                    _n = 2\n",
        "after": "                if False:\n                    _n = 2\n",
        "run": ["scripts/collect_evidence.py"],
    },
    {
        "why": "★出典だけのサイト（SOURCE_ONLY）を名鑑として巡回する"
               "（★名鑑の作りを持たないので、指名されると取りに行ってから落ちる★）★",
        "file": "scripts/directory_index.py",
        "before": "    if conf.get(\"status\") == \"SOURCE_ONLY\":\n",
        "after": "    if False:\n",
        "run": ["scripts/directory_index.py"],
    },
    {
        "why": "★証拠を取る入口（claim_collect）で、転送先を行く前に確かめない"
               "（★許された記事から禁じた道筋へ転送されると、一度取りに行ってから止まる★）★",
        "file": "scripts/claim_collect.py",
        "before": "        _check_target(newurl)            # ★行く前に断る★\n",
        "after": "        pass\n",
        "run": ["scripts/claim_collect.py"],
    },
    {
        "why": "★証拠を取る入口（claim_collect）で、転送先が https かを見ない"
               "（★https→http→https の転送で、途中の http へ取りに行く★）★",
        "file": "scripts/claim_collect.py",
        "before": "    if urllib.parse.urlsplit(str(url)).scheme != \"https\":\n        raise CollectError(f\"転送先が https ではありません",
        "after": "    if False:\n        raise CollectError(f\"転送先が https ではありません",
        "run": ["scripts/claim_collect.py"],
    },
    {
        "why": "★通信の名簿で「.」「..」の段を含む道筋を通す"
               "（★/slot/../logout が文字では /slot の下に見え、許していない道筋へ取りに行ける★）★",
        "file": "scripts/automation_policy.py",
        "before": "    if any(s.strip() in (\".\", \"..\") for s in _segs):\n",
        "after": "    if False:\n",
        "run": ["scripts/automation_policy.py"],
    },
    {
        "why": "★通信の名簿で、前後に空白のあるURLを通す"
               "（★送る前に空白が削られ、判定では通った「/slot/.. 」が相手には /slot/.. として届く★）★",
        "file": "scripts/automation_policy.py",
        "before": "    if str(url) != str(url).strip():\n",
        "after": "    if False:\n",
        "run": ["scripts/automation_policy.py"],
    },
    {
        "why": "★投稿欄の名前を、語のつなぎ目をまたいだ部分一致で探す"
               "（★「SPECIAL BEAST BONUS（SBB）」の飛び先が bbs に見え、投稿欄の無いDMMの機種ページを丸ごと使えなくする★）★",
        "file": "scripts/user_area.py",
        "before": "                    if _k in _starts or _k + len(w) in _ends:",
        "after": "                    if True:",
        "run": ["scripts/user_area.py"],
    },
    # ─── 2026-12-25・総点検で見つけた表示の不具合（チェッカーの無い機種の undefined・早見表の見出しずれ）──
    {
        "why": "★狙い目チェッカーの判定の文に undefined・NaN が出ていても見ない"
               "（★昔の機種5台で「目安はundefinedG〜」が何か月も出ていた＝R19 が素通りに戻る★）★",
        "file": "scripts/audit_render.py",
        "before": "            if BROKEN_TEXT_RE.search(t):",
        "after": "            if False:",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★描画が終わった印が出なくても「終わった」と答える"
               "（★描画の途中・JSが途中で止まったページを、そのまま読んで合格にする★）★",
        "file": "scripts/audit_render.py",
        "before": "    except Exception:                     # noqa: BLE001\n        return False\n\n\nBROKEN_TEXT_RE = ",
        "after": "    except Exception:                     # noqa: BLE001\n        return True\n\n\nBROKEN_TEXT_RE = ",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★目次の期待値が、チェッカーのデータの有無を見ない"
               "（★入力欄だけ出る箱を隠す直しをひな型から外しても、R14 が合格にする★）★",
        "file": "scripts/audit_render.py",
        "before": "        if _bmp_ps.has_checker_data(machine):",
        "after": "        if True:",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★チェッカーのデータが無い機種でも、チェッカーの箱を出すと答える"
               "（★機種行に checker が無いのに入力欄が出て、数値を入れると undefined が表示される★）★",
        "file": "scripts/build_machine_pages.py",
        "before": "    return isinstance(ck, dict) and bool(ck)",
        "after": "    return True",
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": "★要約の箱が無い機種で、狙い目の文を「天井」の見出しの箱として出す"
               "（★見出しと中身が食い違う＝直す前の姿に戻る・昔の機種4台★）★",
        "file": "scripts/build_machine_pages.py",
        "before": "        return [{\"label\": \"狙い目\", \"role\": \"target\", \"value\": strategy}]",
        "after": "        return [{\"label\": \"天井\", \"value\": strategy}, {\"label\": \"ヤメ時\", \"value\": \"-\"}]",
        "run": ["scripts/audit_render.py"],
    },
    # ─── 2026-12-25・50枚あたりG数の「32 と 32.0」（朝の更新タスクが載せられなかった値）──
    {
        "why": "★50枚あたりG数で、同じ数の「.0」の有無の違いを探さない"
               "（★2社が 32G・32.0G と書くと、2AIが一致しても載せられないままになる★）★",
        "file": "scripts/confirmed_values.py",
        "before": "            _forms = same_number_forms(token) if base_field(field) == \"games_per_50\" else []",
        "after": "            _forms = []",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★「.0」の有無の違いを、50枚あたりG数のほかの項目（天井など）にも許す"
               "（★天井 32 を、32.0 としか書いていない出典で支えられる＝書かれた字のまま比べる決まりが緩む★）★",
        "file": "scripts/confirmed_values.py",
        "before": "            _forms = same_number_forms(token) if base_field(field) == \"games_per_50\" else []",
        "after": "            _forms = same_number_forms(token)",
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-12-27・機械割の範囲の「109 と 109.0」（夜の新台タスクが載せられなかった値）──
    {
        "why": "★機械割の範囲で、同じ数の「.0」の有無の違いを探さない"
               "（★2社が 109%・109.0% と書くと、2AIが一致しても載せられないままになる★）★",
        "file": "scripts/confirmed_values.py",
        "before": "            _pct = same_number_forms(token) if base_field(field) == \"payout_range\" else []",
        "after": "            _pct = []",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★機械割の範囲の「.0」の扱いを、設定別の出玉率やほかの項目にも許す"
               "（★書かれた字のまま比べる決まりが緩む★）★",
        "file": "scripts/confirmed_values.py",
        "before": "            _pct = same_number_forms(token) if base_field(field) == \"payout_range\" else []",
        "after": "            _pct = same_number_forms(token)",
        "run": ["scripts/confirmed_values.py"],
    },
    {
        "why": "★機械割の範囲の「.0」の扱いで「%」まで見ない"
               "（★「109枚」と書いた引用で機械割109.0%を支えられる★）★",
        "file": "scripts/confirmed_values.py",
        "before": "            if any(token_in_quote(f + \"%\", q) for f in _pct):",
        "after": "            if any(token_in_quote(f, q) for f in _pct):",
        "run": ["scripts/confirmed_values.py"],
    },
    # ─── 2026-12-26・総点検の残り（表示の検査の守り3つ／自己試験だけを手分けして流す／画面写しの待ち方）──
    {
        "why": '★判定の文の null を、語の境目つきで探す（★「目安はnullG〜」が日本語にはさまれて素通りする★）★',
        "file": "scripts/audit_render.py",
        "before": 'BROKEN_TEXT_RE = re.compile(r"undefined|NaN|\\[object |null")',
        "after": 'BROKEN_TEXT_RE = re.compile(r"undefined|NaN|\\[object |\\bnull\\b")',
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": '★数値を入れる前に判定の文を空にしない（★判定が途中で落ちた欄で、前の欄の文を読んで合格にする★）★',
        "file": "scripts/audit_render.py",
        "before": "      if (rt) rt.textContent = '';   //",
        "after": '      //',
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": '★描画完了の印が出なくても先の検査へ進む（★描きかけのページを読んだ見せかけの赤が並ぶ★）★',
        "file": "scripts/audit_render.py",
        "before": '        return ngs                        # 描画の途中の姿',
        "after": '        pass                        # 描画の途中の姿',
        "run": ["scripts/audit_render.py"],
    },
    {
        "why": '★自己試験の手分けで、流れなかった試験を数えない（★係が途中で倒れても緑で終わる★）★',
        "file": "scripts/ci_repro.py",
        "before": '    missed = [rest[i] for i in range(len(rest)) if i not in done]',
        "after": '    missed = []',
        "run": ["scripts/ci_repro.py"],
    },
    {
        "why": '★写しごとの準備（控えの初期化）を先に流さない（★控えの無い写しで試験が落ちる・見せかけの赤になる★）★',
        "file": "scripts/ci_repro.py",
        "before": '            b = run_cmds(setup, slot) if setup else []',
        "after": '            b = []',
        "run": ["scripts/ci_repro.py"],
    },
    {
        "why": '★画面写しが、記事ページの描画完了の印を待たない（★PCが混むと描きかけの姿を撮って「撮れた」にする★）★',
        "file": "scripts/phone_shot.py",
        "before": '        if kind == "article" and not wait_rendered(page):',
        "after": '        if False:',
        "run": ["scripts/phone_shot.py"],
    },
    # ─── 2026-12-26 モードの材料に、巡回しない出典の控えを入れる ───
    {
        "why": "★モードの材料集め：一覧で決まった機種に、巡回しない出典（パチマガなど）の控えを足さない★",
        "file": "scripts/mode_ask.py",
        "before": "        if source_id(u) not in have:\n            have.add(source_id(u))\n            roots.append(u)\n",
        "after": "        pass\n",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★モードの材料集め：同じ発行者の2つ目の控えまで足す（前作のページで集合が割れる）★",
        "file": "scripts/mode_ask.py",
        "before": "        if source_id(u) not in have:\n",
        "after": "        if True:\n",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★モードの材料集め：控えた出典がいま読めなくても、外して続ける（読み落としたまま『ありません』と書ける）★",
        "file": "scripts/mode_ask.py",
        "before": "        if unread_state and got.get(\"state\") == unread_state:\n",
        "after": "        if False:\n",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★モードの材料集め：巡回しない出典をホストで結び付けない（控えても捨てられる）★",
        "file": "scripts/mode_ask.py",
        "before": "        if cat.get(\"status\") == \"SOURCE_ONLY\" and host \\\n",
        "after": "        if False and host \\\n",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★モードの材料集め：もう材料に入っている発行者の控えまで確かめに行く★",
        "file": "scripts/mode_ask.py",
        "before": "or source_id(u) in taken:\n",
        "after": "or False:\n",
        "run": ["scripts/mode_ask.py"],
    },
    # ─── 2026-12-26・Codex review455 ───
    {
        "why": "★モードの材料集め：隔離中の控えまで確かめに行く（使わないページが読めないだけで機種ごと止まる）★",
        "file": "scripts/mode_ask.py",
        "before": "        if _ms.quarantined(r) or not u or",
        "after": "        if not u or",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★モードの材料集め：1件使えた発行者を覚えない（同じ発行者の2件目が読めないだけで止まる）★",
        "file": "scripts/mode_ask.py",
        "before": "            taken.add(source_id(u))\n",
        "after": "",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★モードの材料集め：確かめる途中で倒れた控えを黙って外す（欠けた材料を全部読めたことにする）★",
        "file": "scripts/mode_ask.py",
        "before": "            raise SourceUnread(f\"控えた出典を確かめられません",
        "after": "            raise RuntimeError(f\"控えた出典を確かめられません",
        "run": ["scripts/mode_ask.py"],
    },
    {
        "why": "★一覧の文とチェッカーの照合：周期の表しか無い機種を飛ばす★",
        "file": "scripts/recheck.py",
        "before": "    if not slots and not any(_al._rate_value(r, dflt) is not None for r in rows):\n",
        "after": "    if not slots:\n",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★一覧の文とチェッカーの照合：天井の説明の次の文にある狙い目まで、天井として消す★",
        "file": "scripts/recheck.py",
        "before": "r\"天井は[^）)/／。]*?(?<!",
        "after": "r\"天井は[^）)/／]*?(?<!",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★一覧の文とチェッカーの照合：大きい数の途中から天井を拾う（11000G を 1000G と読む）★",
        "file": "scripts/recheck.py",
        "before": "／。]*?(?<!\\d)(\\d{2,4})",
        "after": "／。]*?(\\d{2,4})",
        "run": ["scripts/recheck.py"],
    },
    {
        "why": "★手元の再現：本物の控えの置き場で、空の控えを作る命令を流す（控えが消えたことが隠れる）★",
        "file": "scripts/ci_repro.py",
        "before": "            if \"--init\" in str(c).split() and \"UCHIDOKORO_DOCS\" not in env:\n",
        "after": "            if False:\n",
        "run": ["scripts/ci_repro.py"],
    },
    {
        "why": "★写しの送り先を無効にするとき、外から指定された本物の repo を書き換える★",
        "file": "scripts/mutation_check.py",
        "before": "    forget_outer" + "_git()\n    # ★明示した",
        "after": "    # ★明示した",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★手分けした壊し方：1組が赤でも、全体を緑にする★",
        "file": "scripts/mutation_check.py",
        "before": "        if code !" + "= 0:\n            bad.append(f\"{k}組目が赤",
        "after": "        if Fal" + "se:\n            bad.append(f\"{k}組目が赤",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★手分けした壊し方：流れなかったものがあっても気づかない★",
        "file": "scripts/mutation_check.py",
        "before": "        if ran != sort" + "ed(ids):\n",
        "after": "        if Fal" + "se:\n",
        "run": ["scripts/mutation_check.py"],
    },
    {
        "why": "★手分けした壊し方：組に分けるときに一部を落とす★",
        "file": "scripts/mutation_check.py",
        "before": "    return [got[k::n] for k in ran" + "ge(n)]\n",
        "after": "    return [got[k::n] for k in ran" + "ge(1)]\n",
        "run": ["scripts/mutation_check.py"],
    },
]


_SCORE = re.compile(r"(\d+)\s*/\s*(\d+)\s*合格")
_SCORE_ANY = __import__("re").compile(r"(\d+)\s*/\s*(\d+)")


def _run_tests(root: str, scripts: list) -> tuple:
    """その写しで試験を流す。

    返すもの: (1つでも赤いか, どの試験がなぜ赤いか)
    ★理由を返す★＝「壊す前から赤い」とだけ言われても原因に迫れない
      （2026-08-23に実際そうなって、切り分けに時間を使った）。
    """
    # ★★子の文字コードを必ず指定する★★（2026-08-23・実際に踏んだ）
    #   Windowsの既定は cp932 なので、試験が出す「✅」で子が落ちる。
    #   ＝★守りが壊れていなくても赤くなる★ので、道具の判定が全部無意味になる。
    #   手で試すときは PYTHONIOENCODING を付けていたので通り、
    #   道具から呼ぶと落ちる、という食い違いになっていた。
    # ★★読み込み済みファイル（__pycache__）を作らせない★★
    #   （2026-08-27・実際に踏んだ）
    #   写しは1つを使い回すので、前の試験が残した読み込み済みファイルが
    #   次の壊し方に持ち越される。Pythonは **元の日時（秒）と大きさ** だけで
    #   置き換えを判断するので、★大きさが変わらない壊し方（「2」→「1」など）を
    #   同じ秒のうちに書くと、古いものがそのまま使われる★
    #   ＝壊したのに壊れておらず、「守られていません」と誤って報告する。
    #   ★同じ壊し方が、単独だと捕まえ、まとめて回すと捕まえない★という
    #   再現しない答えになり、道具そのものが信用できなくなる。
    # ★★壊した子は、本番の記録に触らせない★★（2026-09-13・台帳#655）
    #   ★直す前に起きていたこと★＝子は本番の環境のまま動くので、
    #   ログの守りを壊した回に**本番のログへ実際に書かれていた**
    #   （実測＝秘密の見張りの記録が1回のまとめ実行で119行増え、
    #     停止済みタスクの当日ログが2本作られた）。
    #   ＝この道具自身が、いま直している事故を起こしていた。
    #   ★控え（DOCS）ごと向け直さない★＝本番の控えを読む試験が多く、
    #   まとめて向けると「壊す前から赤い」になる。記録の行き先だけ移す。
    #   ★ログ以外の置き場も移す★＝完走の印はログとは別の場所にあるので、
    #   記録の行き先だけ移しても、壊した回に本番の印を潰していた（実害あり）。
    _logdir = os.path.join(root, "_mutation_logs")
    _research = os.path.join(root, "_mutation_research")
    os.makedirs(_logdir, exist_ok=True)
    os.makedirs(_research, exist_ok=True)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
               PYTHONDONTWRITEBYTECODE="1", UCHIDOKORO_LOGS=_logdir,
               UCHIDOKORO_RESEARCH=_research)
    env.update(no_push_git_env(os.environ))
    for rel in scripts:
        r = subprocess.run([sys.executable, os.path.join(root, rel),
                            "--selftest"],
                           capture_output=True, text=True,
                           encoding="utf-8", errors="replace", cwd=root,
                           env=env)
        if r.returncode != 0:
            out = (r.stdout or "") + (r.stderr or "")
            # ★★試験の書き方は1つではない★★（2026-08-27）
            #   ★直す前は「❌」で始まる行しか見ていなかった★ので、
            #   「NG 」で書く試験（repair_journal / confirmed_values など）の
            #   失敗を**全部「ただ落ちただけ」に分類**していた。
            #   ＝守られているのに「守られていない」と報告する。
            ng = [x for x in out.splitlines()
                  if x.startswith("❌") or x.startswith("NG ")
                  or x.startswith("失敗: ")]
            # ★★どう捕まえたのかを区別する★★（2026-08-24・Codexの3回目の指摘2）
            #   ★直す前は「終了コードが0以外＝捕まえた」だけだった★ので、
            #   壊し方が**構文エラーになっただけ**でも合格に見えた。
            #   ＝「その守りを見ている試験がある」証拠にならない。
            #   ★試験が❌を出したのか、ただ落ちたのかを必ず表に出す★。
            if ng:
                return "試験が❌", f"{rel}: {ng[0][:70]}"
            # ★★「N/M 合格」も試験の失敗★★（2026-08-24・Codexの19回目）
            #   ★直す前は ❌ で始まる行しか見ていなかった★ので、
            #   「83/84 合格」と出している**本物の試験の失敗**まで
            #   「ただ落ちただけ」に分類していた（20件中18件がこれ）。
            #   ＝道具の分類が雑で、質の判定が信用できなくなっていた。
            for line in out.splitlines():
                m = _SCORE.search(line)
                if m and int(m.group(1)) < int(m.group(2)):
                    return "試験が❌", f"{rel}: {line.strip()[:70]}"
                # ★「N/M 不合格」も試験の失敗★（2026-08-27）
                #   ★合格の形だけ見ていた★ので、
                #   不合格と書いてある行を読み落としていた。
                if "不合格" in line and _SCORE_ANY.search(line):
                    return "試験が❌", f"{rel}: {line.strip()[:70]}"
            why = (out.strip().splitlines() or [""])[-1][:70]
            return "落ちただけ", f"{rel}: {why}"
    return "", ""


# ★時間のかかる試験★（1本で4分ほど＝本番と同じ経路を丸ごと通すため）
#   CIでは外し、手元の通し確認で回す。
SLOW = ("scripts/publish_new_machine.py",)


# ★★CIで何台に分けて回すか★★（2026-11-07）
#   ★なぜ分けるか★＝1台で全部回すと、CIの非常ベル（40分）のうち38分まで来た。
#   ★非常ベルは上げない★（遅くなったことを隠すだけ）。台を増やして同時に走らせる。
#   ★分け方は「番号を順に配る」★＝壊し方 i は (i-1) % SHARDS + 1 番の台。
#   組（同じ試験を流す壊し方）ごとに丸ごと配ると、重い組（grow_machine の97件など）を
#   受け持った台だけが遅くなる。順に配れば、どの組もほぼ等分になる
#   （代わりに「壊す前が緑か」を台ごとに1回ずつ測る＝全体で1割ほど増えるだけ）。
#   ★ワークフローの matrix の shard は [0, 1, …, SHARDS] と一致していること★
#   （0 は自己試験と監査の台）。1つ消すと、その台の分が★黙って試されなくなる★ので
#   selftest が workflow_shard_problems() で見る。
SHARDS = 4
WF = os.path.join(BASE, ".github", "workflows", "pages-rehearsal.yml")


def shard_of(i: int) -> int:
    """壊し方の番号（1から）→ 受け持つ台（1〜SHARDS）"""
    return (int(i) - 1) % SHARDS + 1


def shard_from_env(name: str, environ) -> tuple:
    """分担の指定を環境変数から読む → (台の番号 or None, 問題の文)

    ★CI（GITHUB_ACTIONS=true）で指定が無ければ止める★＝黙って全部を回すと
    40分の非常ベルで切られ、何が起きたか分からなくなる。
    ★手元で指定が無ければ全部を回す★（減らす方向には倒さない）。
    """
    raw = str(environ.get(name) or "").strip()
    if not raw:
        if str(environ.get("GITHUB_ACTIONS") or "") == "true":
            return None, f"CIなのに分担の指定（{name}）がありません"
        return None, ""
    if not raw.isdigit() or not 1 <= int(raw) <= SHARDS:
        return None, f"分担の指定（{name}={raw}）が 1〜{SHARDS} ではありません"
    return int(raw), ""


def _selected(i: int, m: dict, only_index, want, shard) -> bool:
    """壊し方 i をこの回で試すか（check の絞り込みはここだけで決める）"""
    if only_index is not None and i not in only_index:
        return False
    if want and not any(w in m["why"] for w in want):
        return False
    if shard is not None and shard_of(i) != shard:
        return False
    return True


def workflow_shard_problems(text: str) -> list:
    """★ワークフローの分担が、この道具の SHARDS とそろっているか★

    見るもの＝①matrix の shard がちょうど1つで [0..SHARDS] ②分担の台は
    MUT_SHARD を matrix から受け取り、--shard-env MUT_SHARD で呼ぶ
    ③自己試験の台（0）は壊し方の道具を呼ばない（5台全部で回ってしまう）
    ④fail-fast を切ってある（1台が落ちても残りの結果が出る）。
    """
    lines = []
    for ln in str(text or "").replace("\r\n", "\n").split("\n"):
        k = ln.find("#")
        lines.append(ln if k < 0 else ln[:k])
    body = "\n".join(lines)
    bad = []
    hits = re.findall(r"^\s*shard:\s*\[([^\]]*)\]\s*$", body, re.M)
    want = list(range(0, SHARDS + 1))
    if len(hits) != 1:
        bad.append(f"matrix の shard がちょうど1つではありません（{len(hits)} 件）")
    else:
        try:
            got = [int(x) for x in hits[0].split(",") if x.strip()]
        except ValueError:
            got = None
        if got != want:
            bad.append(f"matrix の shard が {got} です（正しくは {want}）")
    if not re.search(r"^\s*fail-fast:\s*false\s*$", body, re.M):
        bad.append("fail-fast: false がありません")
    # ★matrix の exclude / include を使わない★（2026-11-07・Codexの指摘2回）＝
    #   shard の並びを残したまま exclude で台を1つ外すと、その台の分が黙って試されない。
    #   ★鍵の書き方で探さない★＝引用符つき（'exclude':）や {…} の形で何度でも抜けるので、
    #   コメントを落とした本文に★語として在るだけで止める★（いまの本文には1つも無い）。
    if re.search(r"(?i)(?<![A-Za-z0-9_-])(?:exclude|include)(?![A-Za-z0-9_-])", body):
        bad.append("matrix に exclude / include があります（台が黙って外れうる）")
    if len(re.findall(r"^\s*MUT_SHARD:\s*\$\{\{\s*matrix\.shard\s*\}\}\s*$", body, re.M)) != 1:
        bad.append("MUT_SHARD を matrix.shard から受け取っていません")
    calls = re.findall(r"^\s*python scripts/mutation_check\.py(.*)$", body, re.M)
    if len(calls) != 1 or "--shard-env MUT_SHARD" not in calls[0]:
        bad.append("壊し方の道具を、分担つきでちょうど1回呼んでいません")
    m = re.search(r"- name: Self-tests\n(.*?)(?=\n\s*- name: |\Z)", body, re.S)
    if not m:
        bad.append("Self-tests の工程が見つかりません")
    elif "mutation_check.py" in m.group(1):
        bad.append("Self-tests の工程が、まだ壊し方の道具を呼んでいます")
    elif not re.search(r"^\s*if:\s*matrix\.shard == 0\s*$", m.group(1), re.M):
        bad.append("Self-tests の工程が台0だけに絞られていません")
    m2 = re.search(r"- name: Mutation checks\n(.*?)(?=\n\s*- name: |\Z)", body, re.S)
    if not m2:
        bad.append("Mutation checks の工程が見つかりません")
    elif not re.search(r"^\s*if:\s*matrix\.shard != 0\s*$", m2.group(1), re.M):
        bad.append("Mutation checks の工程が分担の台だけに絞られていません")
    return bad


def _rmtree_hard(path) -> None:
    """★読み取り専用でも消す★（2026-08-28・実測で15GB溜まっていた）

    Windows では `.git` の中に読み取り専用のファイルがあるので、
    ふつうの消し方は失敗する。`ignore_errors=True` だと
    ★黙って失敗して、写しが溜まり続ける★（実測: 500件超・15GB）。
    """
    import os as _os_r
    import shutil as _sh_r
    import stat as _st_r

    def _force(func, p, _exc):
        try:
            _os_r.chmod(p, _st_r.S_IWRITE)
            func(p)
        except Exception:                  # noqa: BLE001
            pass

    try:
        _sh_r.rmtree(path, onerror=_force)
    except Exception:                      # noqa: BLE001
        pass


_NO_PUSH_PREFIXES = ("https://", "http://", "ssh://", "git@", "git://")


def no_push_git_env(base_env) -> dict:
    """★★試験として動かす git すべてに「外へは送らない」設定を足す環境変数★★（2026-10-29）

    ★なぜ写しの設定だけでは足りないか★＝写しの中の試験が、さらに自分で写し（clone）を作って
    本物の送り先を設定し直す（ci_repro が本番と同じ検査にするため）と、写しの設定はそこへ届かない。
    10/29 21:27〜21:41 にも、関所の試験の最中に同じコミットが本物へ上がった。
    ★GIT_CONFIG_COUNT は、その子孫のどの repo の git にも効く★（試験が作る file:// の仮の置き場には効かない）
    """
    n = int(str(base_env.get("GIT_CONFIG_COUNT") or "0") or 0)
    out = {}
    for pre in _NO_PUSH_PREFIXES:
        out[f"GIT_CONFIG_KEY_{n}"] = "url.file:///uchidokoro-test-copy-no-push/.pushInsteadOf"
        out[f"GIT_CONFIG_VALUE_{n}"] = pre
        n += 1
    out["GIT_CONFIG_COUNT"] = str(n)
    # ★写しの中だと知らせる★＝関所の push 先の確認が「送れない形」の送り先を認めるのはこのときだけ
    out["UCHIDOKORO_TEST_COPY"] = "1"
    return out


_OUTER_GIT = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX")


def forget_outer_git() -> None:
    """★外から渡された「どの repo を触るか」の指定を忘れる★（2026-12-26・Codex review455）

    GIT_DIR が残っていると、`git -C 写し` でも★本物の .git★ を触る＝写しの送り先を無効にするつもりで
    本物の送り先を書き換える。写しを作ったあとの試験にも引き継がせない。
    """
    for k in _OUTER_GIT:
        os.environ.pop(k, None)


def block_real_push(root: str) -> None:
    """★★試験の写しから、本物のGitHubへは決して送らない★★（2026-10-29）

    ★なぜ★＝写しは .git ごと（鍵の入った送り先の設定ごと）作るので、試験のどれかが写しの中で
    git push まで進むと、写しの先端がそのまま本物の main へ出る。2026-10-29 20:33〜20:45 に、
    手元で push していないコミット（9fe1f3b5・f59aba3b）が本物へ上がっていた（どの試験かは未特定）。
    ★GitHub あての送信だけを、存在しない場所へ向け直す★（pushInsteadOf）＝取ってくる側と、
    試験が自分で作る仮の置き場（file://）への送信には効かない。
    ★向け直せなければ例外★（守れないまま試験を動かさない）
    """
    forget_outer_git()
    # ★明示した pushurl には pushInsteadOf が効かない★（Codex review c299 の2）＝先に全部消す
    for rem in subprocess.run(["git", "-C", root, "remote"], capture_output=True, text=True).stdout.split():
        subprocess.run(["git", "-C", root, "config", "--unset-all", f"remote.{rem}.pushurl"],
                       capture_output=True, text=True)
    bad = False
    # ★https・ssh・scp形式（git@…:）のどれも向け直す★（Codex review 25f9 の1）
    for pre in ("https://", "http://", "ssh://", "git@", "git://"):
        r = subprocess.run(["git", "-C", root, "config", "--add",
                            "url.file:///uchidokoro-test-copy-no-push/.pushInsteadOf", pre],
                           capture_output=True, text=True)
        bad = bad or r.returncode != 0
    # ★送り先を1つずつ確かめる★（まとめた文字列で見ると、1件だけ無効でも残りを見逃す）
    for rem in subprocess.run(["git", "-C", root, "remote"], capture_output=True, text=True).stdout.split():
        g = subprocess.run(["git", "-C", root, "remote", "get-url", "--push", "--all", rem],
                           capture_output=True, text=True)
        urls = [u for u in g.stdout.split() if u]
        # ★許すのは遮断先と file:// だけ★（「://」の有無で見ると scp 形式を見逃す）
        if g.returncode != 0 or not urls or any(not u.startswith("file://") for u in urls):
            bad = True
    if bad:
        raise RuntimeError("★試験の写しの送り先を無効にできません（写しから本物へ送らないため、試験を止めます）★")


def check(only: str = "", fast: bool = False, only_index=None,
          shard=None) -> int:
    tmp = tempfile.mkdtemp(prefix="mut_")
    ng, weak, skipped = [], [], []
    # ★★写しは1つだけ作って使い回す★★（2026-08-23）
    #   ★直す前は壊し方の数だけ丸ごと複製していた★ので、
    #   11回の複製で不安定になり、**全部が「壊す前から赤い」**になった
    #   （道具の判定が信用できない状態＝直したい病気そのもの）。
    #   1つ作って、壊したファイルを毎回**元の中身へ戻す**ほうが速くて確実。
    root = os.path.join(tmp, "work")
    # ★★.git も一緒に写す★★（2026-08-24・壊し方12を足したら判明）
    #   ★直す前は .git を除いていた★ので、
    #   git に問い合わせる検査（監査29の「追跡ファイルの一覧」など）が
    #   **壊す前から赤い**状態になり、その守りを一切確かめられなかった。
    #   ＝★写しが本物と違うと、道具そのものが役に立たなくなる★。
    #   22MB ほどなので、写す方を選ぶ。
    # ★★追跡ファイルだけを写す★★（2026-09-01・Codexのレビュー31の指摘3）
    #   ★はじめは「除外の名簿」にしたが、それは `.gitignore` と一致しない★＝
    #   claim-evidence/raw ／ machines_prev.json ／ x_post_result.json ／
    #   cc.log・as.log ／ ロック類 が、いまだに写しへ入っていた。
    #   ＝★手元にだけある物で壊し方が通る★型を、完全には塞げていなかった。
    #   ★`git ls-files` は index を読むだけで、本体の index を変えない★。
    #   ★`.git` は別に丸ごと写す★＝gitに問い合わせる検査が
    #   「壊す前から赤い」にならないため。
    _ls = subprocess.run(["git", "-C", BASE, "ls-files", "-z"],
                         capture_output=True)
    if _ls.returncode != 0:
        raise SystemExit("★写しを作れません（git ls-files が失敗）★")
    _rels = [x for x in _ls.stdout.decode("utf-8").split("\0") if x]
    if len(_rels) < 100:
        # ★少なすぎるのは、写しが本物と違う状態★（fail-closed）
        raise SystemExit(f"★追跡ファイルが {len(_rels)} 件しかありません★")
    os.makedirs(root, exist_ok=True)
    for _rel in _rels:
        _src = os.path.join(BASE, _rel)
        if not os.path.isfile(_src):
            continue               # index にあるが手元に無い（消した直後など）
        _dst = os.path.join(root, _rel)
        os.makedirs(os.path.dirname(_dst), exist_ok=True)
        shutil.copy2(_src, _dst)
    shutil.copytree(os.path.join(BASE, ".git"), os.path.join(root, ".git"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    block_real_push(root)
    try:
        _want = [x.strip() for x in str(only or "").split(",") if x.strip()]
        tried = 0
        _pristine: dict = {}       # ★ファイルごとの「壊す前の中身」★
        _green: dict = {}          # ★試験の組ごとの「壊す前の結果」★
        for i, m in enumerate(MUTATIONS, 1):
            if not _selected(i, m, only_index, _want, shard):
                continue
            tried += 1
            if fast and any(x in SLOW for x in m["run"]):
                print(f"  --   {i}. {m['why']}（★時間がかかるので飛ばした★）")
                skipped.append(m["why"])
                continue
            p = os.path.join(root, m["file"])
            src = open(p, encoding="utf-8").read()
            # ★★「壊す前の姿」は1回だけ覚える★★（2026-09-15）
            #   ★毎回の書き戻しが効いていることを、ここで実際に確かめる★
            #   （覚えた中身と違っていたら、前の壊し方が残っている）。
            if p not in _pristine:
                _pristine[p] = src
            if src.count(m["before"]) != 1:
                print(f"  ★ND {i}. {m['why']}"
                      f"（目印が {src.count(m['before'])} 件）")
                ng.append(m["why"] + "（目印が見つからない）")
                continue
            # ★★壊す前に、その写しで試験が通ることを確かめる★★
            #   （2026-08-23・作った直後に自分で踏んだ）
            #   ★直す前は「終了コードが0以外＝捕まえた」としていた★ので、
            #   写しの環境エラー（コピーから外したフォルダ等）まで
            #   「捕まえた」と数えていた。＝★道具自身が嘘をつく★。
            #   壊す前が赤いなら、その結果は何の証拠にもならない。
            # ★★同じ「壊す前」を何度も測らない★★（2026-09-15）
            #   ★なぜ速くする必要があったか★＝守りが増えて、
            #   手元でCIを再現する道具の制限時間（30分）の97%まで来ていた
            #   （実測1742秒）。少しでも他の処理が重なると時間切れになり、
            #   ★CIの結果を先に確かめる手段そのものが失われる★。
            #   ★制限時間は上げない★＝遅くなったことを隠すだけ。
            #   ★安全な理由★＝壊した中身は必ず元へ戻すので、
            #   「壊す前の姿」は全部の壊し方で同じ。
            #   ★覚えた姿と違っていたら、覚えを使わずに測り直す★
            #   （前の壊し方が残っている＝そのときは元の動きに戻る）。
            _key = tuple(m["run"])
            if src == _pristine[p] and _key in _green:
                _red, _why = _green[_key]
            else:
                _red, _why = _run_tests(root, m["run"])
                if src == _pristine[p]:
                    _green[_key] = (_red, _why)
            if _red:
                print(f"  ★ND {i}. {m['why']}"
                      "（★壊す前から赤い＝この写しでは確かめられない★）")
                print(f"        {_why}")
                ng.append(m["why"] + "（壊す前から赤い）")
                continue
            open(p, "w", encoding="utf-8", newline="\n").write(
                src.replace(m["before"], m["after"], 1))
            try:
                caught, _cwhy = _run_tests(root, m["run"])
            finally:
                # ★★必ず元の中身へ戻す★★（次の壊し方に持ち越さない）
                open(p, "w", encoding="utf-8", newline="\n").write(src)
            print(("  OK   " if caught == "試験が❌" else "  ★NG ")
                  + f"{i}. {m['why']}"
                  + (f"  ［{caught}］" if caught else ""))
            if caught == "落ちただけ":
                # ★★合格に数えない★★（2026-08-24・Codexの19回目）
                #   ★直す前は合格に数えていた★ので、
                #   構文エラー・環境エラーで落ちただけのものが
                #   「その守りを見ている試験がある」証拠に化けていた。
                weak.append(f"{i}. {m['why']}（{_cwhy[:60]}）")
                ng.append(m["why"] + "（試験が❌を出していない＝ただ落ちただけ）")
            elif not caught:
                ng.append(m["why"])
    finally:
        _rmtree_hard(tmp)          # ★読み取り専用でも消す★
    print()
    if skipped:
        # ★飛ばしたことを黙らない★（「全部OK」に見せない）
        print(f"★{len(skipped)}件は時間の都合で飛ばしました"
              "（手元で python scripts/mutation_check.py を回してください）★")
        for x in skipped:
            print("   -", x)
        print()
    if weak:
        print("★『試験が❌を出した』ではなく『ただ落ちた』もの★"
              "（守りを見ている試験がある証拠にはなりません）")
        for x in weak:
            print("   -", x)
        print()
    if ng:
        print(f"★{len(ng)}件の守りが、試験で守られていません★")
        for x in ng:
            print("   -", x)
        return 1
    # ★飛ばした分を数に含めない★（2026-08-24＝「全部OK」に見せない）
    #   ★1件飛ばして 15/15 と出していた★＝この書き方がまさに
    #   プロジェクトが禁じている「黙って削る」だった。
    # ★★1件も試していないのに「全部OK」と言わない★★（2026-08-24）
    #   ★--only が一致しなくても 61/61 と出ていた★＝
    #   **プロジェクトが禁じている「早すぎる数え方」を道具自身がやっていた**
    #   （監査51で見張っている型そのもの）。
    if tried == 0:
        print("★1件も試していません★（--only が何にも一致しませんでした）")
        return 1
    done = tried - len(skipped)
    print(f"{done}/{tried} 試したものは、すべて試験が捕まえます"
          + (f"（★{len(skipped)}件は未確認★）" if skipped else "")
          + (f"／★全{len(MUTATIONS)}通りのうち絞り込み中★"
             if tried != len(MUTATIONS) else "")
          + (f"（★{SHARDS}台のうち{shard}台目の受け持ち★）"
             if shard is not None else ""))
    return 0


# ★★手元で何組に分けて同時に流すか★★（2027-01-01）
#   ★なぜ★＝grow_machine.py を触った日は壊し方が200件を超え、1件ずつ順に流すと
#   公開前の関所だけで90分かかった（運営者「長いね」）。
#   ★組ごとに別のプロセス・別の写し★＝同じ写しの中で同時に流すと奪い合って落ちる（罠㊷）。
#   ★件数は減らさない★＝受け持った番号が全部報告されたかを、合わせるときに数え直す。
_RAN_LINE = re.compile(r"^  (?:OK  |--  |★NG|★ND) +([0-9]+)[.] ", re.M)


def split_ids(ids, jobs: int) -> list:
    """★純関数★ 壊し方の番号を、順に配って組に分ける（空の組は作らない）"""
    got = sorted(set(ids))
    n = max(1, min(int(jobs), len(got)))
    return [got[k::n] for k in range(n)]


def parallel_problems(parts: list, results: list) -> list:
    """★純関数★ 組の結果を合わせて、赤にする理由を返す

    parts＝組ごとの番号／results＝組ごとの (終了コード, 出力)
    """
    bad = []
    if len(parts) != len(results):
        bad.append(f"組の数が合いません（{len(parts)} 組のうち {len(results)} 組）")
    for k, (ids, (code, out)) in enumerate(zip(parts, results), 1):
        if code != 0:
            bad.append(f"{k}組目が赤です（終了コード {code}）")
        ran = sorted(int(x) for x in _RAN_LINE.findall(str(out or "")))
        if ran != sorted(ids):
            lost = sorted(set(ids) - set(ran))
            bad.append(f"{k}組目の報告が受け持ちと合いません"
                       f"（受け持ち {len(ids)} 件・報告 {len(ran)} 件・無い番号 {lost[:5]}）")
    return bad


def _part_cmd(ids: list, fast: bool) -> list:
    return ([sys.executable, os.path.abspath(__file__), "--ids", ",".join(str(i) for i in ids)]
            + (["--fast"] if fast else []))


def _run_part(ids: list, fast: bool) -> tuple:
    """1組を別のプロセスで流す → (終了コード, 出力)"""
    r = subprocess.run(_part_cmd(ids, fast), cwd=BASE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace",
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def check_parallel(ids, fast: bool, jobs: int, run=None) -> int:
    """壊し方を組に分けて同時に流す（件数は減らさない）"""
    from concurrent.futures import ThreadPoolExecutor
    parts = split_ids(ids, jobs)
    run = run or _run_part
    with ThreadPoolExecutor(len(parts)) as ex:
        results = list(ex.map(lambda p: run(p, fast), parts))
    for _code, out in results:
        print(out.rstrip())
    bad = parallel_problems(parts, results)
    for x in bad:
        print("❌ ★手分けした壊し方★: " + x)
    if bad:
        return 1
    print(f"★{len(parts)}組に分けて、合わせて {sum(len(p) for p in parts)} 件を流しました★")
    return 0


def ids_from_text(text: str) -> tuple:
    """「3,7,9」→ (番号の集合, 断る理由)。★読めない・範囲の外・重なりは断る★（黙って飛ばさない）"""
    got = [x.strip() for x in str(text or "").split(",")]
    if not all(x.isascii() and x.isdigit() for x in got):
        return set(), "番号の並びを読めません"
    nums = [int(x) for x in got]
    if len(set(nums)) != len(nums) or not all(1 <= n <= len(MUTATIONS) for n in nums):
        return set(), "番号が範囲の外か、重なっています"
    return set(nums), ""


def check_one(why_text: str) -> tuple:
    """★名前で1件だけ壊して試す★ → (合格したか, 実際に動かした名前)

    （2026-09-08）
    ★番号を渡す形をやめた理由★＝この中の数え方は1から
    （`enumerate(MUTATIONS, 1)`）だが、名前から番号を探す側は0から
    数えていた。★1つずれた別の壊し方を動かして「合格」と答えていた★
    （台帳#581を、頼んだのとは違う壊し方の結果で閉じた）。
    ＝番号の受け渡しそのものをやめる。

    ★名前で1件に決まらなければ動かさない★（あいまいなまま通さない）。
    ★動かした名前を返す★＝呼ぶ側が「頼んだものと同じか」を確かめられる。
    """
    want = str(why_text or "")
    hits = [(i, m) for i, m in enumerate(MUTATIONS, 1)
            if str(m.get("why") or "") == want]
    if len(hits) != 1:
        return False, ""
    i, m = hits[0]
    code = check("", fast=False, only_index={i})
    return code == 0, str(m.get("why") or "")


def main() -> int:
    ap = argparse.ArgumentParser(description="守りを壊して試験が赤くなるか見る")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--files", default="",
                    help="このファイルを壊す分だけ回す（カンマ区切り）"
                         "＝push の直前に、触ったところだけ確かめる")
    ap.add_argument("--fast", action="store_true",
                    help="時間のかかる試験を飛ばす（CI用）")
    ap.add_argument("--shard-env", default="",
                    help="受け持つ台の番号（1〜SHARDS）を入れた環境変数の名前（CI用）")
    ap.add_argument("--jobs", type=int, default=1,
                    help="--files・--only を何組に分けて同時に流すか（1〜8・組ごとに写しを分ける）")
    ap.add_argument("--ids", default="",
                    help="この番号の壊し方だけ流す（--jobs が組ごとに呼ぶときに使う）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if not 1 <= a.jobs <= 8:
        print("❌ ★--jobs は 1〜8 です★")
        return 2
    if a.list:
        for i, m in enumerate(MUTATIONS, 1):
            print(f"{i:2}. {m['why']}  → {m['file']}")
        return 0
    if a.selftest:
        # ★★名前で選んだ番号が、本当にその名前を指しているか★★
        #   （2026-09-08・実際に1つずれて別の壊し方を動かした）
        #   ★ここは実際には壊さない★＝どれを選んだかだけ見る（速い）。
        _picked = {}

        def _spy(_only, fast=False, only_index=None):
            _picked["idx"] = sorted(only_index or [])
            return 0

        _keep_check = globals()["check"]
        try:
            globals()["check"] = _spy
            _want0 = str(MUTATIONS[0]["why"])
            _ok0, _ran0 = check_one(_want0)
            _last = str(MUTATIONS[-1]["why"])
            check_one(_last)
            _idx_last = list(_picked.get("idx") or [])
        finally:
            globals()["check"] = _keep_check
        _bad_idx = []
        if _ran0 != _want0:
            _bad_idx.append("先頭の壊し方で、動かした名前が違う")
        if _idx_last != [len(MUTATIONS)]:
            _bad_idx.append(
                f"末尾の壊し方の番号がずれている（{_idx_last} / "
                f"正しくは {[len(MUTATIONS)]}）")
        if check_one("そんな名前の壊し方はありませんXYZ")[0] is not False:
            _bad_idx.append("知らない名前でも動かしてしまう")
        if _bad_idx:
            # ★この道具が読み取れる形で出す★（2026-09-08）
            #   ★直す前は普通の文で出していた★ので、壊し方の検査が
            #   「試験が❌を出した」ではなく「ただ落ちただけ」に分類し、
            #   ＝守りを見ている証拠にならなかった（罠⑤）。
            for _b in _bad_idx:
                print("❌ ★番号の選び方が壊れています★: " + _b)
            return 1
        print("★名前から選んだ番号は、その名前を指しています★")

        # ★★写しから本物へ送らない守り★★（2026-10-29）＝明示した pushurl があっても無効になること
        _pt = tempfile.mkdtemp(prefix="mut_push_")
        subprocess.run(["git", "init", "-q", _pt], capture_output=True)
        subprocess.run(["git", "-C", _pt, "remote", "add", "origin", "https://example.invalid/a.git"],
                       capture_output=True)
        subprocess.run(["git", "-C", _pt, "remote", "set-url", "--add", "--push", "origin",
                        "https://example.invalid/b.git"], capture_output=True)
        subprocess.run(["git", "-C", _pt, "remote", "add", "scp", "git@example.invalid:x/y.git"],
                       capture_output=True)
        # ★外から GIT_DIR を渡されていても、触るのは写しだけ★（本物に見立てた repo を指しておく）
        _po = tempfile.mkdtemp(prefix="mut_outer_")
        subprocess.run(["git", "init", "-q", _po], capture_output=True)
        subprocess.run(["git", "-C", _po, "remote", "add", "origin", "https://example.invalid/real.git"],
                       capture_output=True)
        with open(os.path.join(_po, ".git", "config"), encoding="utf-8") as _fh:
            _outer_before = _fh.read()
        os.environ["GIT_DIR"] = os.path.join(_po, ".git")
        try:
            block_real_push(_pt)
        finally:
            _left = os.environ.pop("GIT_DIR", None)
        with open(os.path.join(_po, ".git", "config"), encoding="utf-8") as _fh:
            _outer_after = _fh.read()
        shutil.rmtree(_po, ignore_errors=True)
        if _outer_after != _outer_before or _left is not None:
            print("❌ ★写しの送り先を無効にするつもりで、外から指定された本物の repo を書き換えます★")
            return 1
        _pu = subprocess.run(["git", "-C", _pt, "remote", "get-url", "--push", "--all", "scp"],
                             capture_output=True, text=True).stdout.split()
        if not _pu or not all(u.startswith("file:///uchidokoro-test-copy-no-push/") for u in _pu):
            print("❌ ★写しの送り先（scp形式）が本物のまま残ります★: " + " ".join(_pu))
            return 1
        _pu = subprocess.run(["git", "-C", _pt, "remote", "get-url", "--push", "--all", "origin"],
                             capture_output=True, text=True).stdout.split()
        if not _pu or not all(u.startswith("file:///uchidokoro-test-copy-no-push/") for u in _pu):
            print("❌ ★写しの送り先が本物のまま残ります★: " + " ".join(_pu))
            return 1
        # ★写しの中で新しく作った repo（本物の送り先を設定し直したもの）にも効くこと★
        _pt2 = tempfile.mkdtemp(prefix="mut_push2_")
        subprocess.run(["git", "init", "-q", _pt2], capture_output=True)
        subprocess.run(["git", "-C", _pt2, "remote", "add", "origin", "https://github.com/x/y.git"],
                       capture_output=True)
        _env2 = dict(os.environ, **no_push_git_env(os.environ))
        _pu2 = subprocess.run(["git", "-C", _pt2, "remote", "get-url", "--push", "--all", "origin"],
                              capture_output=True, text=True, env=_env2).stdout.split()
        shutil.rmtree(_pt, ignore_errors=True)        # ★仮の repo は片付ける★（毎回残っていた）
        shutil.rmtree(_pt2, ignore_errors=True)
        if not _pu2 or not all(u.startswith("file:///uchidokoro-test-copy-no-push/") for u in _pu2):
            print("❌ ★試験が新しく作った repo の送り先が本物のまま残ります★: " + " ".join(_pu2))
            return 1
        print("★写しの送り先は無効になっています★")

        # ★★CIの分担★★（2026-11-07）＝4台を合わせると全部・どの台も空でない
        _sh_bad = []
        _by = {}
        for _i in range(1, len(MUTATIONS) + 1):
            _by.setdefault(shard_of(_i), []).append(_i)
        if sorted(_by) != list(range(1, SHARDS + 1)):
            _sh_bad.append(f"受け持ちのある台が {sorted(_by)} です")
        if sum(len(v) for v in _by.values()) != len(MUTATIONS):
            _sh_bad.append("台の受け持ちを合わせても全部になりません")
        if _by and max(len(v) for v in _by.values()) - min(len(v) for v in _by.values()) > 1:
            _sh_bad.append("台ごとの受け持ちの数が偏っています")
        # 絞り込みの関数（check が使う唯一の場所）
        _m0 = {"why": "あいう"}
        if not (_selected(1, _m0, None, [], None)
                and _selected(1 + SHARDS, _m0, None, [], 1)
                and not _selected(2, _m0, None, [], 1)
                and not _selected(1, _m0, {2}, [], None)
                and not _selected(1, _m0, None, ["かき"], None)):
            _sh_bad.append("絞り込み（_selected）が分担どおりに選びません")
        _src_ck = open(os.path.abspath(__file__), encoding="utf-8").read()
        if "if not _selected(i, m, only_index, _want, shard):" not in _src_ck:
            _sh_bad.append("check が絞り込みの関数を通していません")
        # 環境変数の読み方
        if shard_from_env("X", {"X": "2"}) != (2, ""):
            _sh_bad.append("分担の指定 2 を読めません")
        if shard_from_env("X", {"GITHUB_ACTIONS": "true"})[1] == "":
            _sh_bad.append("CIで分担の指定が無いのに止めません")
        if shard_from_env("X", {}) != (None, ""):
            _sh_bad.append("手元で分担の指定が無いとき、全部を回しません")
        for _v in ("0", str(SHARDS + 1), "a", "-1"):
            if shard_from_env("X", {"X": _v})[1] == "":
                _sh_bad.append(f"分担の指定 {_v} を断りません")
        # ワークフローとそろっているか（★本物★と、壊した写し）
        try:
            _wf = open(WF, encoding="utf-8").read().replace("\r\n", "\n")
        except OSError:
            _wf = ""
        for _p in workflow_shard_problems(_wf):
            _sh_bad.append("本物のワークフロー: " + _p)
        _full = "shard: [" + ", ".join(str(x) for x in range(SHARDS + 1)) + "]"
        _drop = _wf.replace(_full, "shard: [" + ", ".join(str(x) for x in range(SHARDS)) + "]")
        if _drop == _wf or not workflow_shard_problems(_drop):
            _sh_bad.append("台を1つ減らしたワークフローを見逃します")
        _back = _wf.replace("          python scripts/check_duplicate.py",
                            "          python scripts/mutation_check.py --fast\n"
                            "          python scripts/check_duplicate.py", 1)
        if _back == _wf or not workflow_shard_problems(_back):
            _sh_bad.append("自己試験の工程に戻した壊し方の道具を見逃します")
        _noenv = _wf.replace(" --shard-env MUT_SHARD", "")
        if _noenv == _wf or not workflow_shard_problems(_noenv):
            _sh_bad.append("分担なしで呼ぶワークフローを見逃します")
        for _kw in ("exclude:", "'exclude':", '"exclude":', "include:"):
            _excl = _wf.replace("        shard: [", "        " + _kw + "\n          - shard: 4\n        shard: [", 1)
            if _excl == _wf or not workflow_shard_problems(_excl):
                _sh_bad.append(f"{_kw} で台を1つ外したワークフローを見逃します")
        _flow = _wf.replace("        shard: [0, 1, 2, 3, 4]",
                            "        shard: [0, 1, 2, 3, 4]\n        x: {exclude: [{shard: 4}]}", 1)
        if _flow == _wf or not workflow_shard_problems(_flow):
            _sh_bad.append("{exclude: …} の形を見逃します")
        _noif = _wf.replace("        if: matrix.shard != 0\n", "")
        if _noif == _wf or not workflow_shard_problems(_noif):
            _sh_bad.append("分担の台に絞っていない工程を見逃します")
        for _b in _sh_bad:
            print("❌ ★CIの分担が壊れています★: " + _b)
        if _sh_bad:
            return 1
        print(f"★CIの分担はそろっています（{SHARDS}台・"
              + "／".join(f"{k}台目 {len(v)}件" for k, v in sorted(_by.items())) + "）★")

        # ★★手元で組に分けて同時に流す★★（2027-01-01）＝合わせると全部・1件でも欠けたら赤
        _pj = []
        for _n, _j in ((203, 4), (1, 4), (3, 4), (8, 1)):
            _ps = split_ids(range(1, _n + 1), _j)
            if sorted(x for p in _ps for x in p) != list(range(1, _n + 1)) \
                    or not all(_ps) or len(_ps) != min(_n, _j):
                _pj.append(f"{_n}件を{_j}組に分けると、合わせて全部になりません")

        def _fake(lose=(), code=0):
            def _r(ids, fast):
                _hit = [i for i in ids if i not in lose]
                return (code if 2 in ids else 0), "".join(f"  OK   {i}. あ（7. い）\n" for i in _hit)
            return _r

        import contextlib as _ctx
        import io as _io
        with _ctx.redirect_stdout(_io.StringIO()):
            _r_ok = check_parallel(range(1, 11), True, 4, run=_fake())
            _r_red = check_parallel(range(1, 11), True, 4, run=_fake(code=1))
            _r_lost = check_parallel(range(1, 11), True, 4, run=_fake(lose=(7,)))
        if _r_ok != 0:
            _pj.append("全部の組が緑なのに赤にします")
        if _r_red != 1:
            _pj.append("1組が赤なのに、全体を緑にします")
        if _r_lost != 1:
            _pj.append("流れなかった壊し方が1件あるのに、全体を緑にします")
        # 本物の出力の4つの形を、どれも1件として数える
        if _RAN_LINE.findall("  OK   1. あ\n  --   2. い\n  ★NG 3. う\n  ★ND 4. え\n        5. お\n") \
                != ["1", "2", "3", "4"]:
            _pj.append("報告の行を数え間違えます")
        if "--ids" not in _part_cmd([3, 7], True) or "3,7" not in _part_cmd([3, 7], True) \
                or "--fast" not in _part_cmd([3, 7], True):
            _pj.append("組ごとの呼び出しに、番号か --fast が入っていません")
        if ids_from_text("3,7") != ({3, 7}, "") or not all(
                ids_from_text(x)[1] for x in ("", "0", "a", "3,3", "3,", str(len(MUTATIONS) + 1))):
            _pj.append("番号の並びの読み方が違います")
        for _b in _pj:
            print("❌ ★手分けが壊れています★: " + _b)
        if _pj:
            return 1
        print("★組に分けても、1件も落としません★")

        # ★この道具自身の試験★＝壊し方の目印が実在するか
        bad = []
        for m in MUTATIONS:
            p = os.path.join(BASE, m["file"])
            src = open(p, encoding="utf-8").read()
            if src.count(m["before"]) != 1:
                bad.append(f"{m['why']}（目印が {src.count(m['before'])} 件）")
        for x in bad:
            print("❌ " + x)
        print(f"{len(MUTATIONS) - len(bad)}/{len(MUTATIONS)} 合格")
        return 1 if bad else 0
    if a.files:
        want = {x.strip().replace("\\", "/")
                for x in a.files.split(",") if x.strip()}
        idx = [i for i, m in enumerate(MUTATIONS, 1)
               if m["file"].replace("\\", "/") in want]
        if not idx:
            print("★このファイルを壊す試験はありません★: " + ", ".join(sorted(want)))
            return 0
        if a.jobs > 1:
            return check_parallel(idx, a.fast, a.jobs)
        return check("", fast=a.fast, only_index=set(idx))
    if a.ids:
        idx, why = ids_from_text(a.ids)
        if why:
            print("❌ ★" + why + "★")
            return 2
        return check("", fast=a.fast, only_index=idx)
    if a.only and a.jobs > 1:
        want = [x.strip() for x in a.only.split(",") if x.strip()]
        idx = [i for i, m in enumerate(MUTATIONS, 1) if _selected(i, m, None, want, None)]
        if not idx:
            print("★1件も試していません★（--only が何にも一致しませんでした）")
            return 1
        return check_parallel(idx, a.fast, a.jobs)
    shard = None
    if a.shard_env:
        shard, why = shard_from_env(a.shard_env, os.environ)
        if why:
            print("❌ ★" + why + "★")
            return 2
        if shard is None:
            print("★分担の指定が無いので、全部を回します★")
    return check(a.only, fast=a.fast, shard=shard)


if __name__ == "__main__":
    raise SystemExit(main())
