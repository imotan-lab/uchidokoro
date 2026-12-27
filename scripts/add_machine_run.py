"""add_machine_run.py — 新台追加タスクの本体（部品を1本につなぐ）。

★これ1つで通る★
  メーカー公式の一覧を見る → 新台を見つける → 名鑑のURLを名前から探す
  → 型式名を確定 → 記事の材料を集める → 記事データを組み立てる

★止まる所は必ず理由を残す★
  「新台なし」で静かに終わるのが一番こわいので、
  取れなかった・決められなかったときは、その晩のログに理由を残す。

★既定は dry-run★
  `--apply` を付けたときだけ書き込む。書き込む前に
  `task_guard`（1日1機種）と `task_lock`（ロック）を必ず通す。

使い方:
    python scripts/add_machine_run.py                 # 見るだけ
    python scripts/add_machine_run.py --apply --ctx <CTXパス>
    python scripts/add_machine_run.py --name "Lすーぱぁびん娘" \\
        --official-url https://... --maker bellco --release 2026-08   # 1機種だけ試す
    python scripts/add_machine_run.py --selftest
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import threading
import sys
import unicodedata

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "scripts"))

# ★出力の文字コードを固定する★（2026-08-01・実際にpushまで通して見つけた）
#   Windowsでパイプ越しに動かすと出力がcp932になり、
#   「✗」を1つ印字しただけで**タスク全体が途中で即死**していた。
#   無人実行の入口なので、ここで固定する（失敗理由が化けて消えるのも防ぐ）。
for _s in (sys.stdout, sys.stderr):
    if _s is not None and hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

import adoption_basis as _ab         # noqa: E402
import build_new_article as _ba       # noqa: E402
import check_duplicate as _cd        # noqa: E402
import at_spec_lookup as _at        # noqa: E402
import fetched_page as _fp           # noqa: E402
import read_failure as _rf           # noqa: E402
import os as _os_lp                 # noqa: E402
import sys as _sys_lp               # noqa: E402
_sys_lp.path.insert(0, _os_lp.path.dirname(_os_lp.path.abspath(__file__)))
import local_paths as _lp           # noqa: E402
import maker_identity_cache as _mic   # noqa: E402
import ceiling_lookup as _cl         # noqa: E402
import cz_lookup as _cz              # noqa: E402
import directory_index as _di         # noqa: E402
import lineage_check as _lc          # noqa: E402
import confirmed_values as _cv        # noqa: E402
import model_code_lookup as _mc       # noqa: E402
import new_machine_watch as _nw       # noqa: E402
import pending_machines as _pend      # noqa: E402
import page_decision as _pdz          # noqa: E402
import claim_identity as _ci          # noqa: E402  ★機種名の芯の照合★
import prepush_gate as _pg            # noqa: E402
import publish_new_machine as _pub    # noqa: E402
import safe_json as _sj               # noqa: E402
import spec_lookup as _sl             # noqa: E402


def _hide(text: str) -> str:
    """★鍵を伏せる★（2026-07-31・Codex20回目）

    remote URL には利用者名と個人アクセストークンが埋め込んである。
    git の失敗メッセージにはそのURLが出ることがあり、
    そのまま画面・ログ・要確認台帳へ入っていた。
    """
    import re
    return re.sub(r"//[^@/\s]*@", "//***@", text or "")


# ★試験の最中は、本番の記録に書かない★（2026-09-13・台帳#655）
#   ★直す前に起きていたこと★＝当日のログ5309行のうち、
#   本物の実行は**1行も無かった**（1096行が試験の偽の機種「L試験機」）。
#   守りを1行ずつ壊して確かめる道具が `run_one` を何百回も動かすため。
#   ＝タスクが止まった晩に、本物の1行が試験の山に埋もれて原因を追えない。
#   ★同じ型を2026-09-09に担当の記録（task_guard）で直したのに、
#     隣にいるこちらを見ていなかった★（罠㊺＝直した場所の隣に同じ形が残る）。
_IN_SELFTEST = False
# ★試験を始める前の既定値が「書く」側だったか★（2026-09-13・Codexの指摘）
#   ★なぜ要るか★＝試験は自分で True／False を置き直すので、
#   ★既定を True にされても両方向とも合格する★（本番で一切書かれなくなる）。
_SELFTEST_DEFAULT_WAS_OFF = False


def _log_write(name: str, msg: str) -> bool:
    """★本番の書き込み口★（ここだけがファイルへ残す）

    ★行き先は `local_paths.LOGS` の1か所★（2026-09-13・台帳#655）＝
    直す前は外の道具（log.py）を別プロセスで起動していたが、
    そちらは置き場を**コードに直書き**しているので、
    守りを1行ずつ壊して確かめる道具から★本番のログを守れなかった★。
    ★書く形は今までどおり★＝`[時:分:秒] 本文`（番兵が完了の印を探すので変えない）。
    ★書けたかどうかを返す★（2026-10-01・Codexの指摘）＝止まった理由の記録は、
    書けたときだけ「記録した」と扱う（書けないのに待ち行列から外すと、どこにも残らない）。
    """
    try:
        import datetime as _dt
        os.makedirs(_lp.LOGS, exist_ok=True)
        stamp = _dt.datetime.now().strftime("%H:%M:%S")
        with open(os.path.join(_lp.LOGS, f"{name}.log"), "a",
                  encoding="utf-8") as fh:
            for ln in str(msg).replace("\r\n", "\n").split("\n"):
                fh.write(f"[{stamp}] {ln}\n")
        return True
    except Exception:                     # noqa: BLE001
        return False                      # ★ログが書けなくても処理は止めない★（成否は返す）


def _log(msg: str) -> bool:
    """★1行ずつファイルに残す★（プロジェクトの最優先ルール）

    無人で動くので、翌朝ログだけで「何を・いくつ・どこに・成否」を追えること。
    画面に出すだけでは、スケジュール実行では何も見えない。
    """
    from datetime import date
    line = f"[{_now()}] {msg}"
    print(line)
    if _IN_SELFTEST:
        return True                       # ★試験では書かない★（台帳#655・書かないのは意図どおり）
    return _log_write(f"add_machine_{date.today().isoformat()}", msg)


def _now() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y/%m/%d %H:%M:%S")


def _record_issue(slug, kind, severity, code, title, detail) -> bool:
    """止まった理由を、その晩のログに必ず残す（2026-10-01・台帳の廃止でログへ）。

    ★残せたかどうかを返す★（2026-07-31・Codex19回目）
      残せなかったのに待ち行列から外すと、**待ち行列にもどこにも無い機種**になる。
    """
    try:
        ok = _log(f"  ★記録 [{code}] {slug}・{kind}・{severity}★ {title}")
        for line in str(detail or "").splitlines():
            ok = _log(f"    {line}") and ok
        if not ok:
            # ★書けなかったら「記録した」と言わない★（2026-10-01・Codexの指摘）
            print(f"★止まった理由をログへ書けませんでした（{code} {slug}）★", file=sys.stderr)
        return bool(ok)
    except Exception as e:                               # noqa: BLE001
        print(f"★止まった理由をログへ書けませんでした: {e}★", file=sys.stderr)
        return False


def zzz_slug_allowed(slug) -> bool:
    """★試験用の名前（zzz_）は、自己試験の最中だけ使ってよい★"""
    return (not str(slug or "").startswith(_pub.TEST_SLUG_PREFIX)
            or os.environ.get(_pub.SELFTEST_MARK_ENV) == "1")


def is_test_marker(left) -> bool:
    """★公開途中の目印が、試験が残したものか★（2026-10-02）

    ★名前（zzz_）と試験用の札の両方で見る★（Codex review210）＝判定は
    publish_new_machine.is_selftest_marker の1か所。
    """
    return _pub.is_selftest_marker(left)


def _forget(seen: dict, maker_id: str, url: str) -> None:
    """★そのURLを「見たことがある」から外す★（2026-07-31・Codex20回目）

    待ち行列にも台帳にも残せなかったときだけ使う。
    既知にしてしまうと翌日から新台に出てこないので、機種が黙って消える。
    """
    ent = (seen.get("makers") or {}).get(maker_id) or {}
    urls = ent.get("urls")
    if isinstance(urls, list) and url in urls:
        urls.remove(url)
        ent["count"] = len(urls)


RECHECK_PER_MAKER = 3


def baseline_titles() -> int:
    """★既知URL全部の題を一度だけ控える★（2026-08-02・Codex29回目）

    ローテ（1社3件/晩）だけだと基準がそろうまで1か月以上かかり、
    その間に使い回されたURLは「新しい題」を基準として覚えてしまう。
    導入時に一度だけ全URLを読み、基準の題をそろえる。
    """
    import random
    import time
    seen = _nw._load_seen()
    titles = seen.setdefault("known_titles", {})
    checked = seen.setdefault("name_checked", {})
    todo = [u for m in (seen.get("makers") or {}).values()
            for u in (m.get("urls") or []) if u not in titles]
    print(f"題が未記録の既知URL: {len(todo)} 件")
    ok = ng = 0
    from datetime import date as _date
    for i, url in enumerate(todo, 1):
        try:
            # ★用途を名乗ってから取りに行く★（2026-08-16・依頼218）
            with _nw.fetching("machine_identity"):
                html = _nw._get(url)
            t = unicodedata.normalize("NFKC", _nw.page_title(html)).strip()
            if t:
                titles[url] = t
                checked[url] = _date.today().isoformat()
                ok += 1
            else:
                ng += 1
                _log(f"  題が空でした: {url}")
        except Exception as e:            # noqa: BLE001
            ng += 1
            _log(f"  基準の題を取れませんでした（ローテが拾い直します）: {url} / {e}")
        if i % 20 == 0:
            _nw._save_seen(seen)          # ★途中で落ちても控えは残す★
            print(f"  {i}/{len(todo)} …")
        time.sleep(0.8 + random.random() * 0.8)
    _nw._save_seen(seen)
    _log(f"基準の題の一括取得: 成功{ok}件 / 失敗{ng}件 / 対象{len(todo)}件")
    print(f"完了: 成功{ok} / 失敗{ng}")
    return 0


def recheck_known(mid: str, r: dict, seen: dict, out: dict) -> None:
    """★既知URLの中身のすり替え検知★（2026-08-02・Codex28回目）

    見張りは「新しいURL」しか見ないので、メーカーが既存URLを
    別機種に使い回すと黙って見逃していた。
    毎晩、確認が最も古い既知URLを少数だけ読み直し、
    覚えている機種名と違えば台帳に残す（人が見る）。
    """
    ent = (seen.get("makers") or {}).get(mid) or {}
    known = [u for u in (ent.get("urls") or []) if u not in set(r.get("new") or [])]
    if not known:
        return
    titles = seen.setdefault("known_titles", {})
    checked = seen.setdefault("name_checked", {})
    # ★「最後に試した日」で回す★（2026-08-02・Codex29回目）
    #   成功した日で回すと、読めないURLが最古のまま先頭に居座り、
    #   同じ3件だけを毎晩試して残りが永久に確認されなかった。
    known.sort(key=lambda u: (checked.get(u, ""), u))
    from datetime import date as _date
    for url in known[:RECHECK_PER_MAKER]:
        checked[url] = _date.today().isoformat()   # ★試したら必ず末尾へ★
        try:
            # ★用途を名乗ってから取りに行く★（依頼218）
            with _nw.fetching("machine_identity"):
                html = _nw._get(url)
        except Exception as e:            # noqa: BLE001
            _log(f"  再確認できませんでした（次のローテで再試行）: {url} / {e}")
            continue
        # ★比べるのは切り詰めた機種名ではなく、題の全文★（Codex29回目）
        #   machine_name はハイフンで切るので「Lシリーズ - 初代」→「 - 新章」の
        #   変化を見分けられなかった。
        now_t = unicodedata.normalize("NFKC", _nw.page_title(html)).strip()
        old_t = titles.get(url) or ""
        if old_t and now_t and old_t != now_t:
            if _record_issue("site", "structural", "MATERIAL",
                       "KNOWN_URL_CONTENT_CHANGED",
                       "既知の公式URLのページ題が変わりました（使い回しの疑い）",
                       f"{url} / {old_t[:80]} → {now_t[:80]}"):
                titles[url] = now_t       # ★台帳に残せた時だけ更新★
                out["problems"].append(
                    f"{url}: ページ題が変わりました（{old_t[:40]} → {now_t[:40]}）")
            continue
        if now_t and not old_t:
            titles[url] = now_t           # 初回は覚えるだけ


# ★入口はDMMぱちタウンだけ★（2026-08-16・台帳#376／2026-08-17に説明を更新）
#   ★「真にすると公式の見張りに戻る」という切り替えは**もうありません**★
#   仕組みごと削除済みです（2026-08-16・台帳#377）。この行が残っていたせいで
#   「まだ戻せる」と読める状態でした（Codex依頼229の指摘）。


# ★★名簿に無いメーカーを人へ知らせるメールは無くした★★（2026-10-10）
#   名簿に無い社は DMM の表示名で進む（dmm_discover.maker_conf）ので、
#   人が名簿へ足すのを待つ場面がもう無い。


def discover_calendar(persist: bool = True) -> dict:
    """★DMMぱちタウンの導入カレンダーから新台候補を出す★（2026-08-16・台帳#376）

    ★P-WORLDから移した★
      P-WORLDの利用規約がプログラムからのアクセスとデータ収集を禁じていた。
      通信そのものは blocked_hosts.py が止める（最後の砦）。

    ★discover() と同じ形を返す★（呼ぶ側を変えないため）。
    ★persist=False（下見）は何も書かない★＝待ち行列にも触らない。
    """
    import dmm_discover as _dd
    out = {"candidates": [], "problems": [], "first_time": [],
           "watched": [], "not_watched": []}
    try:
        got = _dd.run(apply_it=persist)
    except Exception as e:                # noqa: BLE001
        # ★読めなかったことを「新台なし」にしない★
        out["problems"].append(
            f"DMMのカレンダーを読めません: {type(e).__name__}: {e}")
        out["not_watched"].append("dmm-ptown")
        return out
    out["problems"] += got.get("problems") or []
    if got.get("problems"):
        out["not_watched"].append("dmm-ptown")
    else:
        out["watched"].append("dmm-ptown")
    for r in got.get("rebound") or []:
        # ★DMMに遅れて載った機種を、待っていた控えへ結び直した★
        _log(f"  待っていた控えを結び直しました: {r['queue_id']} {r['name']}")
    for q in got.get("queued") or []:
        # ★discover() と同じ形で入れる★（呼ぶ側が official_name / release を読む）
        out["candidates"].append({
            "maker": q["maker"], "url": q["url"],
            "official_name": q["name"],
            "release": {"value": q["release"]}})
        out["first_time"].append(f"{q['name']} / {q['url']}")
        _log(f"  カレンダーから: {q['name']}（{q['maker']}・{q['release']}）")
    for h in got.get("held") or []:
        _log(f"  待たせます: {h['name']} ← {h['reason'][:120]}")
    _log(f"DMMのカレンダー: 候補{got.get('looked', 0)}件 / "
         f"待ち行列へ{len(out['candidates'])}件 / "
         f"待たせた{len(got.get('held') or [])}件 / "
         f"結び直し{len(got.get('rebound') or [])}件")
    return out



def write_maker_relation_record(slug: str, name: str, checks: list,
                                base: str = "") -> str:
    """★控えで通した材料を、判断記録として残す★（2026-08-17・Codex依頼228の指摘7）

    ★なぜ要るか★＝いままで採否の事実は実行の戻り値とログにしか無く、
      「この記事のこの材料が、例外の許可で入った」という対応が後から追えなかった
      （ログは日ごとに流れる）。非公開の判断記録に残しておけば、あとで
      「なぜこの名鑑を使ったのか」をたどれる。

    ★公開物ではない★＝置き場は Documents/uchidokoro/decisions/（リポジトリ外）。
    ★書けなくても処理は止めない★（記録は大事だが、記事の公開を止める理由にはしない）
    """
    if not checks:
        return ""
    import datetime
    day = datetime.date.today().isoformat()
    root = base or os.path.join(_lp.DOCS, "decisions")
    path = os.path.join(root, f"{slug}_{day}_maker.md")
    lines = [
        f"# {name}（{slug}）メーカー欄の採否 — {day}",
        "",
        "★ここに書いてあるのは「会社が同じか」ではありません★",
        "決めたのは「この名鑑ページを、この機種の材料に使うか」だけです。",
        "会社どうしの関係は機械で確かめていません（relationship_verified: false）。",
        "記事のメーカー表記は DMM の値をそのまま使います。",
        "",
    ]
    for c in checks:
        lines += [
            f"## {c.get('url', '')}",
            f"- DMMのメーカー: {c.get('expected', '')}",
            f"- 名鑑のメーカー欄: {c.get('seen', '')}",
            f"- 名簿が指した社: {'/'.join(c.get('owners') or []) or '（なし）'}",
            f"- 票のかたまり: {c.get('vote_key') or '（取れませんでした）'}",
            f"- 突き合わせたDMMの機種: {c.get('machine_name', '')}"
            f"（導入日 {c.get('release_date', '')}）",
            f"- 結論: {c.get('verdict', '')}",
            f"- 根拠の範囲: {c.get('basis_scope', '')}",
            f"- 会社関係の機械確認: {c.get('relationship_verified')}",
            # ★名前を実態に合わせた★（2026-08-17・Codex依頼230）
            #   「材料に使った」ではなく「材料集めの最後まで残った」。
            #   そこから値が採用されたかは、また別のこと。
            f"- 材料集めの最後まで残った: "
            f"{c.get('eligible_at_collection_end')}",
            f"- 記事を作れた: {c.get('article_created')}",
            f"- 型式名の票に入れた: {c.get('model_code_vote_used')}",
            "",
        ]
    try:
        os.makedirs(root, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return path
    except Exception:                      # noqa: BLE001
        return ""


def _host_of_url(url: str) -> str:
    import urllib.parse
    return (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()


def mc_expected(r: dict, maker: str) -> str:
    """そのページに期待している社（読めていなければ引数のメーカー）。"""
    return (r.get("maker_check") or {}).get("expected") or maker


# ★★名鑑の導入日がDMMと違うときの控え方★★（2026-09-13・台帳#657）
#   ★なぜ問いに書くか★＝名鑑は導入日が延びても書き直さないことがある
#   （実例＝L聖闘士星矢 黄金十二宮。名鑑「導入日 2026年10月」／DMM 2026-11-02）。
#   逐語引用の錨は★名鑑がそのページに書いている導入日★で打つので、
#   これを知らせないと、2AIは正しい引用を出しているのに
#   登録のところで断られ続ける（実際に13回空振りした）。
_SEEN_RELEASE_HINT = (
    "★名鑑が書いている導入日がDMMと違うときは、"
    "--release-why-file <なぜ同じ機種のページだと言えるのかを書いたファイル> "
    "を付けて、その名鑑の値を --evidence の4つ目に書いてください★"
    "（『URL|逐語引用|directory_observation|2026-10』の形。"
    "★名鑑ごとに違う日付を書いていてよい★／"
    "名鑑がそろって同じ値なら --seen-release にまとめて書けます）。"
    "★逐語引用の錨は名鑑が書いている導入日で打ちます★＝"
    "名乗った精度のまま引用に在ることを機械が確かめるので、"
    "日を名乗って月しか書いていない引用は通りません。"
    "読者に出る導入日はDMMの値だけなので、古い月が記事に出ることはありません。")


def grant_for(decision, pages) -> dict:
    """★控えで「使う」と決めたページの許可証★（2026-09-12・Codexの指摘）

    ★本番と試験が同じものを通るように切り出した★＝
    直す前は試験が許可証を**手作り**していたので、
    ここを空に壊しても試験が通った（接続部分を試していない＝罠）。

    ★許可証は「本文の指紋」で出す★（2026-08-17・台帳#393）＝
    URLで出していたので、書き方の違い（末尾の / 等）や転送のたびに
    結び直しが必要になり、同じ型の穴が5回続いた。
    指紋なら「確かめた本文そのもの」以外は通らない。
    """
    # ★★何を認めた許可証かも一緒に渡す★★（2026-09-16・台帳#690／CodexのP1）
    #   ★直す前は指紋の集合だけ★だったので、材料を読む側は
    #   「2AIが何を認めたのか」を知らず、★メーカー欄をもう一度確かめて断って★いた。
    #   ＝題が略称で、しかもメーカー欄が無いページ（複合の落ち方）は、
    #   控えを作っても GRANT_MAKER_UNREADABLE で必ず落ちる。
    #   ★落ち方は控えの側が正本★なので、決めたときの落ち方をそのまま渡す。
    # ★★「そのとき期待していた社」も一緒に運ぶ★★（2026-09-16・CodexのP1）
    #   ★落ち方だけだと足りない★＝メーカー欄が無いページでは、
    #   同じ許可証を**別の期待する社**と一緒に渡しても通ってしまう
    #   （読取器はメーカー系の符丁があると照合を飛ばすため）。
    pages = pages or {}
    _meta = {}
    for _n in ((decision or {}).get("relation_checks") or ()):
        _meta[str(_n.get("url") or "")] = {
            "expected": str(_n.get("expected") or ""),
            "reason_codes": tuple(
                _n.get("reason_codes_seen") or _n.get("reason_codes") or ()),
        }
    return {pages[u].text_sha256: _meta.get(u, {"expected": "",
                                           "reason_codes": ()})
            for u in ((decision or {}).get("accepted") or ())
            if u in pages}


def _maker_related(expected: str, seen: str) -> bool:
    """★名鑑のメーカー欄が「関係のある社」か★（2026-09-12・Codexの指摘）

    問いの文を許可条件とそろえるために使う（採否はここで決めない）。
    """
    try:
        import model_code_lookup as _mcl2
        _ow = _mcl2._maker_core_owners(_mic.key_of(seen))
        return bool(_ow) and str(expected) not in _ow \
            and _mcl2._related(str(expected), _ow)
    except Exception:                      # noqa: BLE001
        return False


def _review_question(r, url, maker, machine_name, release_date,
                     body_sha256="") -> str:
    """★2AIに「このページを材料に使ってよいか」を聞く文を作る★

    ★機械が観測した事実だけを書く★（解釈は書かない・2026-09-10の基本方針）。
    ★機械の見立ては「手がかり」であって、判断ではない★（2026-09-17）。
    """
    _obs = [
        f"題「{str(r.get('observed_title') or '')[:80]}」",
        f"メーカー欄「{str(r.get('observed_maker') or '')[:40]}」"
        if str(r.get("observed_maker") or "") else "メーカー欄は読めません",
        f"導入日の欄「{str(r.get('observed_release') or '')[:30]}」"
        if str(r.get("observed_release") or "") else "導入日の欄は読めません",
        ("本文にDMMの正式名が完全一致であります"
         if r.get("name_in_body") else
         "本文にDMMの正式名は完全一致ではありません"
         + ("（★芯は一致しています★）" if r.get("name_in_body_core")
            else "（芯も一致しません）")),
    ]
    return (f"★この名鑑ページを、この機種の材料に使ってよいですか★／{url}／"
            f"DMMの正式名「{machine_name}」（導入日 {release_date}）／"
            f"DMMのメーカー表記「{maker}」／"
            f"機械が見たもの: {' ／ '.join(_obs)}／"
            f"機械の見立て: {str(r.get('reason') or '（問題なし）')[:80]}／"
            "★見立ては手がかりです★＝機械は題や欄の字を見ているだけなので、"
            "本文を読んで判断してください。"
            "決めたら python scripts/maker_identity_cache.py --record "
            "--machine-url https://p-town.dmm.com/machines/<機種ID> "
            f"--target-url {url} "
            # ★★AIごとの判断を別々に渡す★★（2026-09-17・Codexの指摘1）
            #   ★名前を並べるだけでは「2つ動いた」と言えない★＝
            #   片方の実行漏れ・配線切れに気づけない。
            #   ★2つそろって、結論も読んだ本文も一致したときだけ控えます★
            "--decision \"claude|<結論>|<あなたが読んだ本文の指紋>|<理由>\" "
            "--decision \"codex|<結論>|<読んだ本文の指紋>|<理由>\" "
            # ★★いま読んだ本文の指紋をそのまま渡す★★
            #   （2026-09-17・Codexの指摘2）＝控えるときに機械が数え直した値と
            #   突き合わせる。★違えば控えない★＝2AIが読んだあとに相手が
            #   ページを書き換えたということなので、読み直して決め直す。
            f"--evidence \"{url}|<そのページの逐語引用（8〜120字）>"
            "|directory_observation\" "
            "で控えてください（★引用がそのページに在ることは機械が確かめます★）"
            f"／★あなたが読んだ本文の指紋: {body_sha256 or '（渡されていません）'}★")


def maker_material_decision(looks, slug, maker, cache=None, cache_ok=True,
                            verdict_of=None, machine_name="",
                            release_date="", pages=None) -> dict:
    """★どの名鑑ページを材料に使うか★＝**2AIが決める**（2026-09-17）

    ★運営者の指示★
      ＞ もうさ、機械的に見るのやめたら？
      ＞ シンプルに行かない？ 検索する項目だけ決めてさ、2AIで拾ってくるだけ。

    ★直す前★＝ここでメーカー欄を4つに分け（MATCH/RELATED/UNKNOWN/MISMATCH）、
    題の落ち方を3つに分け（ACCEPT/REVIEW/HARD_REJECT）、
    「どの落ち方なら控えで救えるか」まで機械が決めていた。
    ★歯止めになっていなかった★＝正しい答えを止め（モンハンライズが8晩・
    ウミンチュ・聖闘士星矢）、1つ直すと次の書き方で止まる、を繰り返していた。

    ★いまの形★
      ①控えで「使わない」と決めてある → 外す
      ②控えで「使う」と決めてある     → 使う
      ③機械が見て何も落ちていない     → そのまま使う
      ④それ以外（機械が何か見つけた） → 2AIへの問いにする（その晩は使わない）

    ★③を残す理由★＝題に正式名がそのまま入っているページを
    「使ってよいか」と聞くのは、判断ではなく観測を聞いているだけ。
    ★外したのは「落ちたときに、機械が救えるかどうかを決める」層★。
    ＞ 機械が弾いたら、それはAIの出番の合図（2026-08-11・運営者）

    ★通信しない・記録しない・ログも出さない★＝決めるだけ。

    返すもの:
      accepted   … 控えで「使う」と決まっているURL
      bad        … 材料からも票からも外すURL
      unconfirmed… ★まだ確かめていない★（「別の機種だから外した」ではない）
      questions  … 2AIへの問い
      relation_checks … 控えで通したページの記録（判断記録に残す）
    """
    if verdict_of is None:
        def verdict_of(url, page=None):
            if not (cache_ok and slug):
                return None
            # ★対象そのものを渡す★（2026-08-17・Codex依頼229の指摘1）
            # ★確かめる本文＝あとで読取器が読む本文★（台帳#393）
            return _mic.verdict_for(slug, cache, material_url=url,
                                    runtime_page=page)
    accepted, rejected, questions, notes = set(), set(), [], []
    # ★★控えを読めないなら、どのページも使わない★★
    #   （2026-08-17・Codex依頼232の指摘）
    #   ★穴だったところ★＝控えが読めないと `verdict_of` が常に「答えなし」を
    #   返すので、**「使わない」と決めてあるページかどうかも分からない**まま
    #   材料にも型式名の票にも残っていた。
    #   ★読めない＝安全とは言えない★ので、その晩はこの機種を止める。
    if not cache_ok:
        return {"accepted": set(),
                "rejected_by_cache": {r["url"] for r in looks or []},
                "bad": {r["url"] for r in looks or []},
                # ★控えを読めない＝「別の機種だから外す」ではない★
                #   （2026-09-08・Codexの指摘）読めていないので未確認に数える。
                "unconfirmed": {r["url"] for r in looks or []},
                "questions": [], "relation_checks": [],
                "cache_unreadable": True}
    for r in looks or []:
        _url = str(r.get("url") or "")
        v = verdict_of(_url, (pages or {}).get(_url))
        # ★①「使わない」と決めた控えは、必ず効かせる★
        #   （2026-08-17・Codex依頼230の指摘1）
        #   2AIが「使わない」と決めた判断は、ページの見え方が変わっても消えない。
        if v == "REJECT_MATERIAL":
            rejected.add(_url)
            continue
        if v == "ACCEPT_MATERIAL":
            accepted.add(_url)
            try:
                import source_lineage as _sl2
                _vk = _sl2.vote_key_of_url(_url)
            except Exception:              # noqa: BLE001
                _vk = ""
            notes.append(
                {"url": _url, "expected": maker,
                 "seen": str(r.get("observed_maker") or ""),
                 "vote_key": _vk,
                 "machine_name": machine_name, "release_date": release_date,
                 # ★決めたのは会社の同一性ではない★（依頼228の指摘5）
                 "verdict": "ACCEPT_MATERIAL",
                 "basis_scope": _mic.BASIS_SCOPE,
                 "eligible_at_collection_end": None,
                 "article_created": None,
                 "model_code_vote_used": False})
            continue
        # ★★③機械が何も見つけなかったページだけ、そのまま使う★★
        #   ＝題に正式名がそのまま入っていて、ほかに気づいたことも無い。
        #   ★ここは判断ではない★ので2AIに聞かない（毎晩全ページを
        #   聞きに行くと、締切のある夜のタスクが終わらない）。
        #   ★★「何か見つけた」は符丁が1つでも付いたこと★★
        #     （2026-09-17・Codexの指摘）
        #     ★直す前★＝`identity_ok` だけを見ていた。題の検査に通った時点で
        #     これは真になり、★そのあとメーカー欄が別の社だと分かっても
        #     真のまま★なので、機械が食い違いを観測しているのに
        #     2AIに聞かずに採用していた。
        #     ★メーカー違いを機械で拒否はしない★（それが8晩止めた原因）。
        #     ★観測したなら、黙って通さずに2AIへ渡す★のが今の決まり。
        #   ★★符丁だけを信じない★★（2026-09-17・Codexの指摘3）
        #     ★直す前★＝`reason_codes` だけを見ていたので、
        #     同定する側が「メーカー欄が別の社だ」と観測しながら符丁を
        #     付け忘れる退行が起きると、★また黙って採用★に戻る。
        #     ＝観測した事実（state）そのものも見る。
        #     ★これは旧4分類の復活ではない★＝**拒否はしない**。
        #     一致（MATCH）以外なら「機械が何か見つけた」として2AIへ回すだけ。
        _mc_state = (r.get("maker_check") or {}).get("state")
        if r.get("identity_ok") and not (r.get("reason_codes") or []) \
                and _mc_state in (None, "", "MATCH"):
            accepted.add(_url)
            continue
        # ★④機械が何か見つけた＝2AIへの問いにする★
        #   （落ち方の種類で「救えるか」を機械が決めない）
        if not slug:
            continue                       # どの機種の控えか決められない
        questions.append({
            # ★1ページにつき1判断★（Codex依頼234の指摘5）
            "key": f"review:{slug}:{_url}",
            "text": _review_question(
                r, _url, maker, machine_name, release_date,
                body_sha256=str(getattr((pages or {}).get(_url),
                                        "text_sha256", "") or "")),
        })

    # ★★材料に残せるのは、2AIが「使う」と決めたものだけ★★
    #   ★「使わない」と「まだ確かめていない」を分ける★（2026-09-08・Codex）
    #   ★直す前は、外した理由を全部ひとまとめにしていた★ので、
    #   読めていないのに「読む先（全部）」と言っていた（罠㊽）。
    bad, unconfirmed = set(), set()
    for r in looks or []:
        u = str(r.get("url") or "")
        if u in accepted:
            continue
        bad.add(u)
        if u in rejected:
            continue                       # ★2AIが決めた除外＝確定★
        unconfirmed.add(u)
    return {"accepted": accepted, "rejected_by_cache": rejected,
            "bad": bad, "unconfirmed": unconfirmed,
            "questions": questions, "relation_checks": notes,
            "cache_unreadable": False}

def _mark_unread(got, keys, why, log=None) -> None:
    """★読めなかったものを、判定と問いの両方へ届かせる★（2026-09-08）

    ★なぜ関数にするか★＝読めなかったページは、判定へ来る前に
    一覧から外れる場所が**4か所**ある（取得失敗・転送／メーカーの照合／
    転載照合／名鑑の一覧そのもの）。★どこか1か所でも書き忘れると、
    「読む先（全部）」という嘘が出る★ので、入口を1つにする。

    ★URLではなく出どころの名前を渡す★＝転送されたURLをそのまま
    2AIへ渡すと、別の機種のページを読ませかねない。
    「どのサイトが読めなかったか」だけ伝えれば、2AIは自分で探せる。
    """
    names = set()
    for k in keys or []:
        s = str(k or "").strip()
        if not s:
            continue
        if "//" in s:
            try:
                from urllib.parse import urlsplit as _us
                s = _us(s).netloc or s
            except Exception:                                # noqa: BLE001
                pass
        names.add(s)
    if not names:
        return
    got.setdefault("unread", set()).update(names)
    msg = f"読めなかった出典があります（{why}）: " + " ".join(sorted(names))
    got.setdefault("problems", []).append(msg[:300])
    if log:
        log("  ★" + msg[:200] + "★")


def _collect_all_urls(urls, pages, log=None) -> tuple:
    """★その機種のページを全部並べる★（本体＋下位）→ (URLの並び, 問題)

    （2026-09-08・運営者の指示「当たり前に全部見ろよって話」）
    ★取りに行かない★＝下位の一覧は、もう取ってある本体のHTMLから読む。
    ★読めなくても止めない★＝本体だけでも渡す（材料が減るより良い）。
    ★ただし黙って進まない★（2026-09-08・Codexの指摘5）＝
      読めなかった理由は必ず返し、2AIへの問いにも出す。
      そうしないと「全部読んだ前提」で判断させてしまう。
      ★下位ページが上限を超えたときも同じ★＝`page_corpus` は
      「途中まで読ませない」ために空を返す。呼ぶ側が黙って本体だけで
      進めると、その安全策を無効にしてしまう。
    """
    out = list(urls or [])
    bad = []

    def _note(msg):
        bad.append(msg)
        if log:
            log("  ★" + msg + "★")

    try:
        import os as _o
        import page_corpus as _pc
        import safe_json as _sj0
        _cats = _sj0.read_json(
            _o.path.join(BASE, "assets", "data", "directory-catalogs.json"),
            expect=dict)
        _dirs = _cats.get("directories") or {}
    except Exception as e:                                   # noqa: BLE001
        _note("下位ページを全部は並べられませんでした"
              f"（名鑑の設定を読めません: {type(e).__name__}）")
        return out, bad
    for u in list(urls or []):
        pg = (pages or {}).get(u)
        html = getattr(pg, "cleaned_html", None) or getattr(pg, "html", None)
        if not html:
            _note("下位ページを全部は並べられませんでした"
                  f"（本文が手元にありません: {u}）")
            continue
        _done = False
        import re as _re_u
        for _k, _c in _dirs.items():
            # ★★その名鑑のURLかは「機種ページの形」で見る★★
            #   （2026-09-08・自分で誤検知を出して直した）
            #   ★機種IDの決まりで見てはいけない★＝
            #   その決まりは**下位ページを持つ名鑑にしか無い**ので、
            #   下位ページを持たない名鑑（ちょんぼりすた）が
            #   「どの名鑑にも当てはまらない」になり、毎回警告が出ていた。
            _mp = str(_c.get("machine_page_pattern") or "")
            try:
                if not _mp or not _re_u.match(_mp, u):
                    continue
            except _re_u.error:
                continue
            try:
                subs, why = _pc.sub_urls(_c, u, html)
            except Exception as e:                           # noqa: BLE001
                _note("下位ページを全部は並べられませんでした"
                      f"（{u}／{type(e).__name__}: {str(e)[:60]}）")
                _done = True
                break
            if why:
                _note("下位ページを全部は並べられませんでした"
                      f"（{u}／{why}）")
                _done = True
                break
            _done = True
            add = [s for s in subs if s not in out]
            if add:
                out += add
                if log:
                    log(f"  読む先に下位ページを足しました: {len(add)}件"
                        f"（{_c.get('name') or _k}）")
            elif subs:
                pass                       # ★もう入っている＝正常★
            break
        if not _done:
            # ★どの名鑑の形にも当てはまらないURL★
            #   （名鑑を増やしたのに設定を足し忘れた、などで起きる）
            _note("下位ページを全部は並べられませんでした"
                  f"（どの名鑑の決まりにも当てはまりません: {u}）")
    return out, bad


def benefit_target_field(mb: dict) -> str:
    """★その問いが「この項目名で記録して」と案内する項目名★（missing_benefit_questions と同じ決め方）"""
    rec = mb.get("record") if isinstance(mb.get("record"), dict) else {}
    fld = str(mb.get("field") or "")
    if (str(rec.get("after_event") or "") == "設定変更"
            and str(rec.get("kind") or "") == "GAME"):
        return "reset#" + (fld.split("#", 1)[1] if "#" in fld else f"ceiling-{mb.get('amount')}")
    return fld or "ceiling"


def model_code_conflict_waived(slug: str, looks) -> bool:
    """★名鑑ごとに型式名が食い違っていても、2AIが「同じ機種」と控えた食い違いなら True★（2026-12-03）

    ★控えと、いま食い違っている型式名の集まりが完全に同じときだけ★（新しい書き方が増えたら止める）。
    ★控えが読めなければ False★（止めたまま＝誤同定で別の機種を出さない）。
    """
    import model_code_same as _mcs
    pairs = {(str(r.get("url") or ""), _mcs.norm(r.get("model_code")))
             for r in (looks or []) if r.get("model_code")}
    if len({k for _, k in pairs}) < 2:
        return False
    try:
        return _mcs.accepted(slug, pairs)
    except Exception:                                    # noqa: BLE001
        return False


def unanswered_benefit_rows(slug: str, rows) -> list:
    """★2AIがもう答えた候補は問いにしない★（2026-10-29）

    ★なぜ★＝記録済み（パリピ孔明の設定変更後428G）や、2AIが「出典に無い読み違い」と決めた候補
    （同じく9スルー天井）でも、毎朝同じ問いが出続けていた（10/21〜29のログ）。
    答えた印＝①案内している項目名で確定値が記録済み ②ceiling_dismiss で読み違いと控え済み。
    ★控えが読めないときは外さない★（問いが出るほうが安全）。
    """
    rows = [mb for mb in (rows or []) if isinstance(mb, dict)]
    if not slug or not rows:
        return rows
    # ★どちらか片方でも読めなければ、1件も外さない★（Codex review efdd1f8f の3）
    try:
        done = set(_cv.for_slug_checked(slug))
        import ceiling_dismiss as _cd
        dis = _cd.dismissed(slug)
    except Exception:                                    # noqa: BLE001
        return rows

    # ★前の名前は、それを持つ問いが1件だけのときに限って使う★（review379 の1＝但し書きなしの前の記録1件で
    #   液晶と実の2つの問いがどちらも消えた）
    from collections import Counter as _Counter
    _olds = _Counter(f9 for mb in rows for f9 in set(mb.get("old_fields") or []))
    # ★ほかの問いの今の名前と同じ前の名前は使わない★（review380 の1＝但し書きなしの問いの今の名前が、液晶の問いの前の名前になっていた）
    _curs = {benefit_target_field(mb) for mb in rows}

    def _answered(mb) -> bool:
        # ★前の版が案内した項目名でも答え済みと見る★（Codex review378 の1＝但し書きを読むようになって指紋が変わり、
        #   答え済みの設定変更後の天井を聞き直し、新しい名前で記録すると見出しが2行になった）
        fs = [benefit_target_field(mb)] + [benefit_target_field({**mb, "field": f9})
                                            for f9 in (mb.get("old_fields") or []) if _olds[f9] == 1
                                            and benefit_target_field({**mb, "field": f9}) not in _curs]
        if any(f in done for f in fs):
            return True
        # ★読み違いの控えは、いま読んだ先が控えたときの読んだ先に収まるときだけ効く★
        #   （新しい出典に載ったら問いを戻す・Codex review efdd1f8f の1）
        urls = {u for u in (mb.get("urls") or []) if str(u).startswith("http")}
        # ★読み違いの控えは、ほかの問いと共有する前の名前でも照合する★（2026-12-12・Codex review411 の2＝
        #   「500G（モードAのみ）」「500G（モードA限定）」が但し書きの書き方で2つに分かれ、両方を読んだ前の控えが効かなくなった）＝
        #   控えは読んだ先が収まるときだけ効くので、読んでいない出典の問いは隠さない（記録の照合は今までどおり一意な名前だけ）
        fs_all = fs + [benefit_target_field({**mb, "field": f9}) for f9 in (mb.get("old_fields") or [])]
        return any(f in dis and bool(urls) and urls <= dis[f] for f in fs_all)
    return [mb for mb in rows if not _answered(mb)]


def _dismissed_ok(names, urls, dismissed) -> bool:
    """★読み違いの控えが効くか★＝名前が控えにあり、いま読んだ先が控えたときの読んだ先に収まる（恩恵の問いと同じ決まり）"""
    us = {u for u in (urls or []) if str(u).startswith("http")}
    if not isinstance(dismissed, dict):
        return False
    return any(f in dismissed and bool(us) and us <= set(dismissed[f] or ()) for f in names)


def drop_dismissed_adopted(ceilings: dict, dismissed) -> list:
    """★2AIが読み違いと控えた天井を、採った材料から外す★（review381 の4＝問いは消えても材料に残り、見出しが重なって止まった）

    外した天井の項目名を返す。★控えの決まりは問いと同じ（読んだ先が収まるときだけ）★。
    """
    out = []
    keep = []
    for c in (ceilings or {}).get("adopted") or []:
        names = set(c.get("_fields") or ())
        if names and _dismissed_ok(names, c.get("_urls"), dismissed):
            out.append(sorted(names)[0])
            continue
        keep.append(c)
    if out:
        ceilings["adopted"] = keep
    return out


def counter_split_questions(need_third, done=frozenset(), dismissed=None) -> list:
    """★液晶／実の但し書きつきで割れた天井を、候補ごとの問いにする★（2026-12-09・Codex review374 の3）

    ★候補のどれかに但し書き（count_note）があるときだけ★＝それ以外の食い違いは今までどおり problems の1行。
    液晶ゲーム数と実ゲーム数の別々の天井なら、両方を別の項目名で、count_note を2語で記録してもらう。
    """
    out = []
    for nt in (need_third or []):
        cands = [c for c in (nt.get("candidates") or []) if isinstance(c, dict)]
        if not any(_cl._counter_word(c.get("count_note")) in ("液晶ゲーム数", "実ゲーム数")
                   or _cl.counting_note(c.get("count_note")) for c in cands):
            continue                    # ★但し書きの無い食い違いは今までどおり problems の1行★
            #   ★但し書きは書き方を問わず問いにする★（2026-12-12・review388 の1・391＝原文のまま残して割れたもの。前兆込みも含む）
        if len(cands) < 2 and not any(c.get("noteless_field") for c in cands):
            #   ★ただし2語でない但し書き（設定変更時のみ など）の候補は1つでも聞く★（2026-12-12・Codex review405 の2＝
            #   2出典とも「600G（設定変更時のみ）」で保留になると問いが出ず、但し書きなしの前の記録が記事に残った）
            continue                    # ★候補が1つ（1出典だけ）＝割れていない・記録もできない＝今までどおり problems の1行★（エージェントの指摘）
        # ★前の名前は、ほかの候補と共有していないときだけ使う★（review381 の2＝但し書きなしの前の記録1件で両候補が答え済みになった）
        from collections import Counter as _Cn
        _old_n = _Cn(f9 for c9 in cands for f9 in set(c9.get("old_fields") or []))
        _cur_n = {c9.get("field") for c9 in cands}

        def _settled(c):
            # ★今の名前か（一意な）原文の名前で記録済み、または読み違いと控え済み（読んだ先が収まるとき）★（review380 の3・381 の2・3）
            names = {c.get("field")} | {f9 for f9 in (c.get("old_fields") or [])
                                         if _old_n[f9] == 1 and f9 not in _cur_n}
            # ★但し書きなしの前の名前は、記録の照合には使わない（控えの照合だけ）★（2026-12-12・Codex review404 の2＝
            #   但し書きを読む前の「但し書きなし」の記録だけで、条件〈設定変更時のみ など〉のある候補が答え済みになった）
            if bool((names - {c.get("noteless_field")}) & set(done)) or _dismissed_ok(names, c.get("urls"), dismissed or {}):
                return True
            # ★ほかの候補と重なる前の名前の控えは、材料から外すときと同じ決まりで見る★（2026-12-12・Codex review398 の3＝
            #   控えの読んだ先に収まるのがこの候補だけなら、材料からは外したのに、問いは答えていないとして出し直していた）
            for f9 in sorted(set(c.get("old_fields") or ())):
                if _old_n[f9] < 2 or f9 in _cur_n:
                    continue
                others = [c2.get("urls") for c2 in cands if c2 is not c and f9 in (c2.get("old_fields") or ())]
                if (_dismissed_ok({f9}, c.get("urls"), dismissed or {})
                        and not any(_dismissed_ok({f9}, o9, dismissed or {}) for o9 in others)):
                    return True
            return False
        if all(_settled(c) for c in cands):
            continue                    # ★候補が全部答え済み＝2AIはもう答えた★（review379 の4・380 の3）
        parts = []
        for c in cands:
            urls = [u for u in (c.get("urls") or []) if str(u).startswith("http")]
            # ★恩恵も添える★（2026-12-12・Codex review386＝恩恵だけ違う2候補で、どちらの項目名がATか文面から分からなかった）
            # ★確度・モード・条件も添える★（review400 の2＝「AT濃厚」と「AT確定」の2候補が同じ文面になり、どちらの項目名か選べなかった）
            _ex = "".join(f"・{jp}＝{c.get(k)}" for k, jp in (("certainty", "確度"), ("mode", "モード"), ("after_event", "条件"))
                          if c.get(k))
            parts.append(f"{c.get('amount')}（区間＝{c.get('counted') or 'なし'}・恩恵＝{c.get('benefit') or 'なし'}{_ex}"
                         f"・原文の但し書き＝{c.get('count_note') or 'なし'}"
                         f"・読んだ先＝{'・'.join(urls) if urls else '控えなし'}"
                         f"・記録するときの項目名＝{c.get('field') or '（無し＝この候補は記録しない）'}）")
        out.append(
            f"★{nt.get('jp') or '天井'}が割れています（{nt.get('why') or ''}）★：候補＝" + " ／ ".join(parts)
            + "／★液晶ゲーム数と実ゲーム数の別々の天井なら★、それぞれを confirmed_values.py --record で★候補に添えた項目名★"
            "（区間・数え方ごとに違う名前＝ほかの区間の記録を上書きしない）に、値の count_note を「液晶ゲーム数」「実ゲーム数」のどちらかで書いて記録してください"
            "／同じ天井の食い違いなら、正しい方だけを記録し、誤りの方は ceiling_dismiss.py --apply で読み違いとして控えてください"
            "（★控えないと翌晩また聞かれます★）"
            # ★同じ天井の書き方違いの候補も片づけ方を言う★（2026-12-12・Codex review410 の2＝片方を記録しても、もう片方が毎晩聞き直された）
            "／★値が同じで但し書きの書き方だけが違う候補（同じ天井）なら★、1つを記録し、残りの候補の項目名は ceiling_dismiss.py --apply で控えてください"
            "（★記録した値は控えでは消えません★）"
            # ★適用の条件の但し書きなら reset#… へ・ceiling の候補は控える★（2026-12-12・Codex review403 の1・2）
            + ("／" + _cl.CONDITION_NOTE_HINT
               if any(_cl.counting_note(c.get("count_note"))
                      and _cl._counter_word(c.get("count_note")) not in ("液晶ゲーム数", "実ゲーム数") for c in cands) else "")
            + "／★同じ区間の但し書きなしの前の記録があれば★、液晶と実のどちらかを確かめて count_note を足して記録し直すか、"
            "confirmed_values.py --forget で外してください（残すと同じ見出しが2行になり書き込みが止まります）")
    return out


def missing_benefit_questions(rows) -> list:
    """★恩恵が読み取れなかった天井を、2AIへの問いにする★
    （2026-09-27・台帳#717）

    ★1か所に切り出した理由★＝試験が同じ文の組み立てを**書き写して**いたので、
    本番だけが壊れても試験は緑のままだった（2026-09-27・Codexの指摘）。
    いまは本番も試験もこの関数を通る。

    ★問いに必ず入れるもの★
      ・読めた値（回数・単位）と、何を数えるか
      ・★2AIが実際に開けるURL★（票の系列IDではない）
      ・★候補ごとに別の項目名★（`--field ceiling` 固定だと、2つ目の答えが
        1つ目と既存の記録を上書きする）
      ・恩恵の分からない天井は記事に出さない、という決まり
    """
    out = []
    for mb in (rows or []):
        if not isinstance(mb, dict):
            continue
        c = f"（{mb['counted']}）" if mb.get("counted") else ""
        urls = [u for u in (mb.get("urls") or []) if str(u).startswith("http")]
        where = ("・".join(urls) if urls
                 else "★読んだページのURLが控えられていません★")
        # ★どの天井の話かを見分けられるように★（2026-09-27・Codexの指摘）＝
        #   項目名だけ分けても、★モードだけ違う2件は同じ文面で2つ並ぶ★。
        ident = mb.get("ident") or {}
        ii = ("／".join(f"{k}＝{v}" for k, v in ident.items())
              if isinstance(ident, dict) else "")
        ipart = f"（{ii}）" if ii else ""
        # ★★記録する値に入れる項目は、機械が読めた分をそのまま渡す★★
        #   （2026-09-27・Codexの指摘・実測で再現）＝案内が
        #   `kind・amount・unit・benefit・counted` だけだったので、
        #   ★モードだけ違う2件を案内どおり記録すると値が同一になり、
        #   材料へ取り込むときに2件目が黙って捨てられた★。
        rec = mb.get("record") if isinstance(mb.get("record"), dict) else {}
        rp = ("／".join(f"{k}={v}" for k, v in rec.items())
              or "kind・amount・unit・counted")
        # ★2語でない但し書き（モードAのみ など）が付いていれば、ほかの条件の案内を添える★（2026-12-12・Codex review405 の1＝
        #   設定変更後の短縮の文の「500G（モードAのみ）」を reset#… へ案内し、記事では設定変更後全般の天井に見えた）
        _cn9 = str(rec.get("count_note") or mb.get("count_note") or "")
        _nh = ("／★但し書き（" + _cn9 + "）がモード・上位STなどのほかの条件なら、どの項目にも記録しないでください★"
               "（記事にその条件を出せる欄がありません・★この問いの項目名を ceiling_dismiss.py --apply で控えないと翌晩また聞かれます★）"
               if _cl.counting_note(_cn9) and _cl._counter_word(_cn9) not in ("液晶ゲーム数", "実ゲーム数") else "")
        # ★原文の1文があれば添える＝文の中の限定（モードA限定で など）を2AIが読む★（2026-12-12・Codex review408 の1）
        if mb.get("sentence"):
            _nh += ("／★原文の文＝「" + str(mb["sentence"]) + "」★（この文にモード・上位STなどの限定があれば、どの項目にも記録しないでください）")
        # ★★設定変更後に短くなるゲーム数天井は、朝一・リセットの記録へ案内する★★
        #   （2026-10-04・pw_10501 で実際に起きた）＝下の案内どおり天井の項目へ
        #   記録すると、天井・恩恵の欄に「設定変更後」と書かれない2本目の
        #   ゲーム数天井ができ、★監査36（同じ見出しの重複）が書き込みを毎回取り消す★。
        #   サイトの作りでは、この天井は `reset#ceiling`（CEILING_SHORTENED）で、
        #   朝一・リセット情報の欄に「設定変更後の天井」として出る。
        #   ★判定は記録の値（機械が読めた after_event と kind）だけで決める★
        if (str(rec.get("after_event") or "") == "設定変更"
                and str(rec.get("kind") or "") == "GAME"):
            rc = f"／counted={rec['counted']}" if rec.get("counted") else ""
            # ★但し書きも引き継ぐ★（Codex review374 の4＝同じAT間600Gの液晶と実が案内どおりだと同じ値になり1件に減った）
            rc += f"／count_note={rec['count_note']}" if rec.get("count_note") else ""
            # ★★項目名は候補ごとに分ける★★（2026-10-04・Codexの指摘1）＝
            #   `reset#ceiling` 固定だと、設定変更後の天井が2つ（CZ間・AT間など）
            #   ある機種で★あとの答えが前の記録を上書きする★（記録は項目名で入れ替わる）。
            #   候補の項目名（`ceiling#game-600-e455c4`）の「#」より後ろを使う。
            rf = benefit_target_field(mb)      # ★答えた印を探す側と同じ決め方★
            out.append(
                f"★{mb.get('jp') or '天井'}{c} は "
                f"{mb.get('amount')}{mb.get('unit') or ''} と読めましたが、"
                f"{ipart}"
                "★これは設定変更後に短くなる天井です★"
                "／出典で設定変更後に短くなることを確かめられたら、"
                f"confirmed_values.py --record --field {rf} で記録してください"
                f"（値に入れる項目＝kind=CEILING_SHORTENED／games={mb.get('amount')}{rc}）"
                "／★天井の項目名（ceiling# で始まる名前）では記録しないでください★"
                "（天井・恩恵の欄に「設定変更後」と書かれない2本目の天井ができ、"
                "同じ見出しの重複として書き込みが毎回取り消されます）"
                "／★項目名はこの候補のためのものです★（ほかの reset# の記録を上書きしないため）"
                "／★同じ事実を reset# の項目（reset#ceiling・reset#cz・reset#at など）で"
                "既に記録してあれば、答えなくてかまいません★"
                f"（読んだ先: {where}）" + _nh)
            continue
        out.append(
            f"★{mb.get('jp') or '天井'}{c} は "
            f"{mb.get('amount')}{mb.get('unit') or ''} と読めましたが、"
            f"{ipart}"
            "★到達したときの恩恵が読み取れていません★"
            "／出典を読んで恩恵を確かめ、確かめられたら "
            f"confirmed_values.py --record --field {mb.get('field') or 'ceiling'}"
            f" で記録してください（値に入れる項目＝{rp} ＋ benefit）"
            "／★この項目をひとつでも省かないでください★"
            "（省くと、項目名が別でも値が同じに見えて、"
            "2件目が材料へ取り込むときに捨てられます）"
            "／★項目名はこの候補のためのものです★"
            "（`ceiling` のままにすると、ほかの天井の記録を上書きします）"
            "／★恩恵の分からない天井は記事に出しません★"
            f"（読んだ先: {where}）" + _nh)
    return out


def gather(*a, **k):
    """★何のために取りに行くかを名乗ってから中身を動かす★

    （2026-08-16・依頼219の指摘1）
    前は共有の値へ直接入れていたので、**抜けたあとも残って**いた。
    残ると、そのあとの「名乗っていない取得」が材料として通ってしまい、
    関所の意味が崩れる。★囲みにして必ず元へ戻す★
    """
    import new_machine_watch as _nwp
    with _nwp.fetching("claim_material"):
        return _gather(*a, **k)


def settle_own_dmm_page(results: dict, slug: str, log=None) -> None:
    """★一覧の候補が複数でも、その中に自分のDMMの機種ページがあればそれに決める★

    （2026-12-28・更新タスクの自己修正）DMMの一覧には同じ名前の昔の機種も残っている
    （2026年と2008年の「快盗天使ツインエンジェル2」）。番号まで確かめて登録した
    自分のページが候補にあるのに、毎朝「決められない」で外していた。
    ★名前の近さや新しさでは選ばない★＝slug の番号（dmm_＜機種ID＞）と、
    DMMの機種ページの番号が同じものだけ。ほかの名鑑の候補には触らない。
    本人性の検査（題・メーカー・導入日）は、このあと今までどおり通る。
    """
    v = (results or {}).get("dmm-ptown") or {}
    if v.get("state") != "AMBIGUOUS_CANDIDATES":
        return
    own = {u for u in v.get("candidates") or []
           if _dmm_machine_id(u) and f"dmm_{_dmm_machine_id(u)}" == slug}
    if len(own) != 1:
        return
    v.update(state="FOUND", url=own.pop(), why="")
    if log:
        log(f"  同じ名前の候補が複数ありましたが、自分の機種ページに決めました: {v['url']}")


def _gather(name: str, maker: str = "", slug: str = "",
            machine_name: str = "", release_date: str = "") -> dict:
    """1機種ぶんの材料を集める。★止まった理由も返す★

    ★machine_name / release_date は「DMMの機種ページで確かめた値」★
      （2026-08-17・Codex依頼229の指摘1）メーカー欄の控えを引くときに、
      控えが名乗る機種がこの機種と同じかを突き合わせるために使う。
      渡されなければ控えは効かない（fail-closed）。
    """
    # ★材料は最初から同じ形★（2026-09-15・台帳#669）＝None だと「読み取り器に到達しなかった」だけで打ち切られていた
    got = {"name": name, "urls": [], "model_code": None,
           "material": empty_material(),
           "problems": [],
           # ★★既定は「そろっていない」★★（2026-09-08・Codexの指摘）
           #   早く終わる道が何本もあるので、★書き忘れたら安全側★になる形にする。
           "unread": set(), "all_urls_complete": False}
    fr = _di.find(name)
    settle_own_dmm_page(fr["results"], slug, _log)
    got["urls"] = _di.found_urls(fr)
    # ★★一覧そのものを読めなかった名鑑は「読めていない」★★
    #   （2026-09-08・Codexの指摘）
    #   ★直す前★＝この2つは `unused_msgs` に入るだけで、
    #   型式の票がそろうと**記録からも消えて**いた。
    #   ＝「2件は読めた、3件目は一覧が壊れていた」でも「全部読んだ」と
    #   2AIに言っていた。
    #   ★HEALTHY_NO_MATCH は別★＝一覧は正常に読めていて、その時点で
    #   載っていないことを確かめられた＝「読めていない」ではない。
    _mark_unread(
        got,
        [d for d, v in fr["results"].items()
         if v.get("state") in ("CATALOG_UNHEALTHY", "AMBIGUOUS_CANDIDATES")],
        "一覧を読めない・候補を決められない", _log)
    # ★使わない名鑑の問題は「票が成立した」と分かってから抑制する★
    #   （2026-08-02・Codex27〜28回目。URLが2件あるだけでは2票ではない＝
    #     型式の独立2票が成立して初めて、3件目の曖昧さを記録だけにしてよい）
    unused_msgs = [f"{did}: {v['state']} {v['why']}"[:160]
                   for did, v in fr["results"].items() if v["state"] != "FOUND"]
    _log(f"材料集め開始: {name} / 名鑑{len(got['urls'])}件 "
         + " ".join(f"{d}={v['state']}" for d, v in fr["results"].items()))
    if len(got["urls"]) < 2:
        # ★★DMM単独の例外★★（2026-08-23・運営者決定）
        #   「新台公開1週間前でもDMMしかない状態なら、DMMのだけを正として
        #     記事にしていいよ」
        #   ★ここを通さないと、採否の判定（adoption_basis）まで到達しない★
        #   ＝実測でこれに気づいた。抽出器へ配線しただけでは、
        #     材料集めの入口で早期returnしていて一度も呼ばれなかった。
        #   ★通してよいのは「1件だけ・それがDMM・導入が近い」ときだけ★。
        #   値ごとの採否はこのあと adoption_basis が6条件で判断する
        #   （ここは入口を開けるだけで、採用を決めてはいない）。
        #   ★控えに別の出典があるなら、それは「DMMしかない」ではない★
        #     （2026-08-23・Codexの敵対的レビューP0。索引は1ページしか
        #       読めない名鑑があるので、記事があるのに出ないことが実際にある）
        _other_here, _other_why_here = _ab.other_sources_known(slug, got["urls"])
        _solo_ok = (len(got["urls"]) == 1
                    and bool(_dmm_machine_id(got["urls"][0]))
                    and bool(machine_name) and bool(release_date)
                    and _ab.near_release(str(release_date))
                    and not _other_here)
        if not _solo_ok:
            got["problems"] += unused_msgs    # ★なぜ足りないかも残す★
            got["problems"].append(
                f"名鑑の個別ページが {len(got['urls'])} 件しか見つかりません（2件以上が要る）")
            if _other_here:
                # ★なぜ例外を使わなかったかを残す★（黙って落とさない）
                got["problems"].append(
                    "DMM単独の例外は使いませんでした: " + _other_why_here[:120])
            # ★★ここで返さない★★（2026-09-15・運営者の指示）
            #   ＞ 機械的なところで止まっているものは止まらずに2AIに回すように。
            #   ★直す前★＝読める1件も読まず、2AIへの問いも作らず、
            #     2AIが確定させた値の合流にも届かないまま終わっていた。
            #   ★数の決まりは消していない★＝独立2票を数えるのは
            #     source_lineage.independent() で、値ごとの採否は
            #     adoption_basis が決める。1件しか無い値は need_third に落ちて
            #     記事には出ない。＝ここで消したのは**近道だけ**。
        else:
            # ★1件で進む理由は必ず残す★（黙って例外を通さない）
            got["problems"] += unused_msgs
            got["single_source_exception"] = True
            _log("  ★DMM単独の例外で材料集めを続けます★"
                 f"（導入{release_date}・7日前以降／運営者決定 2026-08-23）")
    # ★★DMMの機種ページは、DMM自身の決まりで確かめる★★（2026-08-22・台帳#453）
    #   ★なぜ分けるか（Codexの設計レビュー）★
    #     DMMの機種ページには**専用の同定経路がすでにある**
    #     （機種ID・canonical・転送先・機種名・種別・メーカー・導入年月）。
    #     そこを通ったページに、さらに汎用のSEO題検査を重ねると、
    #     ★DMMが題に何を書くかという、こちらに関係のない事情で落ちる★。
    #     実際 pw_10510（スマスロ タコスロ）は、題の後ろの「ボーナストリガー」を
    #     飾りとして分解できないだけで材料からも票からも外れ、5日間止まった。
    #
    #   ★「DMMのページなら無条件で通す」ではない★＝
    #     ここで束（機種ID・機種名・メーカーの表示名・導入日）を渡し、
    #     材料として取ってきた**その本文**に対して同じ束を確かめ直す。
    #
    #   ★確かめ済みの値が無いときは束を渡さない★（fail-closed）＝
    #     machine_name / release_date は「DMMの機種ページで確かめた値」で、
    #     渡されていなければ今までどおり汎用の題検査を通す。
    _maker_names = []
    if maker:
        try:
            import dmm_discover as _dd_names
            _c = _dd_names.maker_conf(maker)
            _maker_names = [str(x) for x in
                            ([_c.get("name")] + list(_c.get("directory_names") or []))
                            if x]
        except Exception:                 # noqa: BLE001
            _maker_names = []             # 読めない＝束を弱めない（下で使わない）

    def _ident_for(u: str):
        mid = _dmm_machine_id(u)
        if not mid or not machine_name or not release_date:
            return None                   # ★確かめた値が無ければ渡さない★
        if not _maker_names:
            return None                   # ★メーカーを縛れないなら渡さない★
        return {"machine_id": mid, "name": machine_name,
                "maker_names": _maker_names, "release": release_date}

    # ★★DMM単独で採ってよいかの文脈★★（2026-08-23・運営者決定）
    #   「新台公開1週間前でもDMMしかない状態なら、DMMのだけを正として
    #     記事にしていいよ」
    #   ★渡せる条件は _ident_for と同じ★＝DMMの機種ページで
    #   機種名・メーカー・導入日を確かめられているときだけ。
    #   ★確かめていなければ空で渡す★＝空なら今までどおり独立2票のみ採用
    #   （adoption_basis 側が fail-closed で落とす）。
    #   ★導入日が月までしか分からないときも例外は効かない★
    #   （near_release が日精度を要求する）。
    _adopt_ctx = {}
    if machine_name and release_date and _maker_names:
        # ★★「DMM単独」と名乗る前に、控えを確かめる★★
        #   （2026-08-23・Codexの敵対的レビューP0）
        #   索引は1ページしか読めない名鑑があるので、
        #   ★記事があるのに索引に出ない★ことが実際に起きる（台帳#468）。
        #   控えに別の発行者の出典があるなら、それは「DMM単独」ではない。
        #   ★読めないときは例外を通さない★（fail-closed）
        # ★★ここでは仮に置くだけ★★（2026-09-20・運営者の判断＝C案）
        #   ★同定・メーカー照合・転載照合で外れる分は、ここまで来ても
        #   まだ確定していない★ので、材料を読む直前に数え直す（下の再計算）。
        _other, _other_why = _ab.other_sources_known(slug, got["urls"])
        _adopt_ctx = {"release_date": str(release_date),
                      # ★この導入日はDMMの機種ページで確かめたもの★
                      "release_source": "dmm-ptown",
                      "identity_verified": True,
                      "other_sources_known": bool(_other),
                      "other_sources_why": _other_why}

    # ★名鑑にも期待するメーカーを渡す★（2026-08-02・Codex40回目）
    # ★★材料に使う候補を、ここで1回だけ取る★★（2026-08-17・台帳#393）
    #   ★以前は「材料集め」「控えの再確認」「4つの読取器」が
    #   それぞれ取り直していた★ので、確かめた本文と読む本文が同じである
    #   保証が無く、同じ型の穴が5回続いた。
    #   ここで取った器を、控えの再確認と読取器の両方へ渡す。
    #   ★取れなかったページは材料にしない★（fail-closed）
    _pages, _drop = {}, set()
    for _u in list(got["urls"]):
        try:
            _pg = _fp.fetch(_u, "claim_material")
        except _fp.PageError as e:        # noqa: BLE001
            _log(f"  （取れないので材料から外します）{_u} → {str(e)[:90]}")
            got["problems"].append(f"材料のページを取れません: {str(e)[:100]}")
            # ★★型のついた失敗は、そのまま2AIへの問いにする★★
            #   （2026-09-10・CodexのP0）★直す前はここで文字列にして捨てていた★ので、
            #   問いは「文言の名簿」に載っている言い回しでしか作られなかった。
            #   ＝新しい失敗が増えるたびに名簿を足す羽目になっていた。
            _q2 = _rf.question_for(e)
            if _q2:
                got.setdefault("read_questions", []).append(_q2)
            _drop.add(_u)
            continue
        # ★★取りに行った先と着いた先が違うページは使わない★★
        #   （2026-08-17・Codex依頼238のP1）
        #   ★控えで救う側だけ転送を見ていた★＝厳格な同定に通る「普通の
        #   ページ」は素通りしていたので、別ページへ転送されていても
        #   その本文が同じ機種に見えれば公開まで到達し得た。
        #   ★ここで一括して見る★＝例外側と通常側で扱いを分けない。
        if _mic.url_key(_pg.requested_url) != _mic.url_key(_pg.final_url):
            _log(f"  （別のページへ転送されるので材料から外します）"
                 f"{_u} → {_pg.final_url}")
            got["problems"].append(
                f"材料のページが転送されます（{_u} → {_pg.final_url}）")
            _drop.add(_u)
            continue
        _pages[_u] = _pg
    # ★★外すときは、材料の一覧と票の両方から外す★★
    #   （取れなかったURLを残すと、読取器が自分で取り直してしまう）
    if _drop:
        # ★★2件を下回って早く終わる道より前に記録する★★
        #   （2026-09-08・Codexの指摘）★直す前は最後にまとめて数えていた★ので、
        #   残りが2件未満になった機種は、判定も2AIへの問いも作られなかった。
        _mark_unread(got, _drop, "取れない・転送される", _log)
        got["urls"] = [u for u in got["urls"] if u not in _drop]
        # ★票（looks）はこのあと got["urls"] から作る★（2026-09-15）＝
        #   取得を先にしたので、外したURLはそもそも同定にかからない。
        if len(got["urls"]) < 2:
            got["problems"].append(
                f"名鑑の個別ページが {len(got['urls'])} 件しか残りません"
                "（取れない・転送されるページを除いた結果）")
            # ★止めない★（2026-09-15・上と同じ理由）
    # ★★同定は、材料を読むのと同じ本文で行う★★（2026-09-15・台帳#675）
    #   ★直す前★＝ここで1回取り、材料を読むときにもう1回取っていた。
    #   ＝分類・2AIへの問い・実際に読む本文が別の写しになり、
    #   ★観測した題やメーカー欄が、記事の材料になった本文と食い違いうる★。
    #   控えを当てる条件に本文の指紋を使うので、ここが同じでないと
    #   2AIが決めた控えが永久に効かない。
    looks = [_mc.lookup(u, name, expected_maker=maker,
                        dmm_identity=_ident_for(u),
                        page=_pages.get(u)) for u in got["urls"]]
    # ★★約束が守られているかを、その場で確かめる★★
    #   （2026-08-17・Codex依頼230の厚みの指摘）
    #   メーカーを期待して引いたなら、判定（state）が必ず返るのが約束。
    #   返っていないものを「判定なし＝素通り」にすると、隣の契約が変わった
    #   ときに**メーカーの関門を静かに抜ける**。読めなかった扱い（UNKNOWN）に
    #   倒しておく＝使わない側（fail-closed）。
    if maker:
        for r in looks:
            if not (r.get("maker_check") or {}).get("state"):
                r["maker_check"] = {"state": "UNKNOWN", "seen": "",
                                    "expected": maker, "owners": []}
    # ★メーカー違いと判明した名鑑は、材料・転載照合からも外す★
    #   （2026-08-02・Codex41回目。型式の票からしか外していなかったので、
    #     同名の別メーカー機のページが材料の2票に復活できた）
    # ★メーカー欄を名簿で解決できない名鑑も、票・材料とも不採用★
    #   （2026-08-02・Codex51回目。同名別会社機を異なる2名鑑が載せると
    #     誤った型式・スペックを2票一致として公開できてしまう。
    #     実在の別名は directory_names に足せば通る＝待ち行列側の失敗にとどまる）
    # ★同定に落ちたページも材料から外す★（2026-08-02・Codex56回目。
    #   他社名の題（GEN_MARK_CONFLICT）等で型式照合に落ちたページが、
    #   理由の文字列が DIRECTORY_MAKER_* でないため材料収集に復活していた。
    #   本人と確かめられていないページは票にも材料にもしない）
    # ★★メーカー欄の4つは「観測」＝採否を決めない★★（2026-09-17・運営者の指示）
    #   MATCH / RELATED / UNKNOWN / MISMATCH は `maker_check.state` の観測。
    #   ★どれであっても、控えで「使う」と決まっていれば使う★
    #   （★直す前は UNKNOWN と MISMATCH を2AIに聞かずに黙って外していた★＝
    #     会社の表記が違うだけで中身を持つ唯一のページが捨てられ、
    #     モンハンライズが8晩止まった。
    #     ★会社の表記が違うことは、そのページが別機種である理由にならない★）。
    #   ★決めるのは `maker_material_decision` の1か所★（試験もそこを通す）。
    #   ★同名で別メーカーの機種は実在する★
    #   （パチスロ犬夜叉＝2016年ロデオ／2022年クロスアルファ）ので、
    #   ★控えが無いまま「名簿に無いだけ」を通さない★＝2AIへの問いにする。
    #   ★控えが読めないときは止める★（fail-closed）
    _cache_ok, _cache = True, None
    try:
        _cache = _mic.load()
    except Exception as e:                # noqa: BLE001
        _cache_ok = False
        _log(f"  ★メーカーの控えを読めません（この機種は今夜は止めます）★: {e}")
        # ★★型のついた符丁で止める★★（2026-09-15・CodexのP0）
        #   ★直す前★＝この文は止める理由の名簿に入っておらず、
        #   「全部のURLが外れて2件を下回る」の**ついで**で止まっていただけだった。
        #   名鑑の件数で止めるのをやめた瞬間、★控えを読めないまま
        #   2AIの確定値だけで記事を作れる★状態になっていた（罠㊳）。
        #   ★これは機械的な件数不足ではない★＝過去に「使わない」と決めた
        #   判断を確かめられない状態なので、止めてよい関門。
        got["problems"].append(
            f"{MAKER_CACHE_UNREADABLE}メーカー照合の控えを読めません"
            f"（{str(e)[:100]}）"
            "／★読めない＝「使わないと決めたページ」があるかも分からない"
            "ので、材料を使いません★")
    # ★判定は maker_material_decision に集めてある★（試験もそこを通す）
    _dec = maker_material_decision(looks, slug, maker, _cache, _cache_ok,
                                   machine_name=machine_name or name,
                                   release_date=release_date,
                                   pages=_pages)
    # ★控えで「使う」と決めたページの許可証★（2026-08-17・台帳#390）
    #   材料を読む部品も**それぞれ**同定をやり直すので、ここで通しただけでは
    #   値を読む段階でまた落ちる。同じ許可を全部の読取器へ渡す。
    # ★★許可証は「本文の指紋」で出す★★（2026-08-17・台帳#393）
    #   URLで出していたので、書き方の違い（末尾の / 等）や転送のたびに
    #   結び直しが必要になり、同じ型の穴が5回続いた。
    #   指紋なら「確かめた本文そのもの」以外は通らない。
    _grant = grant_for(_dec, _pages)
    got["maker_questions"] = _dec["questions"]
    _bad_maker = _dec["bad"]
    for _n in _dec["relation_checks"]:
        # ★「同じ会社」とは言わない★（2026-08-17・Codex依頼228の指摘5）
        #   決めたのは会社の同一性ではなく、この名鑑ページを材料に使うこと。
        _log(f"  （メーカー欄はDMMと違うが、控えでこのページを材料に使うと"
             f"決めてある）{_n['url']} → {_n['seen']} ⇔ {_n['expected']}")
        got.setdefault("maker_relation_checks", []).append(_n)
    _mark_unread(got, _dec.get("unconfirmed") or set(),
                 "メーカー欄を確かめられない", _log)
    if _bad_maker:
        _bad_msgs = []
        for r in looks:
            if r["url"] in _bad_maker:
                _log(f"  （同定・メーカー欄の照合により票・材料からも除外）"
                     f"{r['url']} → {r['reason']}")
                _bad_msgs.append(str(r["reason"]))
        got["urls"] = [u for u in got["urls"] if u not in _bad_maker]
        # ★★票のほうからも同時に外す★★（2026-08-17・Codex依頼231の指摘1）
        #   ★消し漏らしていたところ★＝材料の一覧（urls）だけ削って、
        #   型式名と登場年月を数える `looks` を削っていなかった。そのため
        #   「控えで使わないと決めたページ」の型式名が独立票に残り、
        #   採用されると `regulatory_model_code` として**公開物に出る**経路が
        #   あった。★材料と票は必ず同時に外す★
        looks = [r for r in looks if r["url"] not in _bad_maker]
        if len(got["urls"]) < 2:
            got["problems"] += unused_msgs
            got["problems"] += _bad_msgs      # ★なぜ除外したかを行列・台帳に残す★
            got["problems"].append(
                f"名鑑の個別ページが {len(got['urls'])} 件しか見つかりません"
                "（2件以上が要る・メーカー欄の照合で除いた結果）")
            # ★止めない★（2026-09-15・上と同じ理由）
    # ★出典どうしが転載でないか確かめる★（2026-07-31・実際に見つけた）
    #   やんちゃプレスはちょんぼりすたと本文が17行そのまま同じだった。
    #   登録簿に無い転載を2票に数えると、独立2出典の意味が無くなる。
    lin = _lc.check(got["urls"])
    # ★照合できなかったページは、そのページだけを票・材料から外す★
    #   （2026-08-02・Codex53回目。31回目は全体をBLOCKINGにしていたため、
    #     3件目の名鑑が一時的に落ちただけで、独立を確かめ終えた正常な
    #     2票まで公開不能になった。独立か不明なページを票に入れない、
    #     という31回目の目的は「外す」ことでそのまま守られる）
    _lin_failed = set(lin.get("failed") or [])
    if _lin_failed:
        _mark_unread(got, _lin_failed, "転載照合で取れない", _log)
        for u in sorted(_lin_failed):
            _log(f"  （転載照合で取得できず・票と材料から除外）{u}")
        got["urls"] = [u for u in got["urls"] if u not in _lin_failed]
        looks = [r for r in looks if r["url"] not in _lin_failed]
        if len(got["urls"]) < 2:
            got["problems"] += unused_msgs
            got["problems"].append(
                f"名鑑の個別ページが {len(got['urls'])} 件しか見つかりません"
                "（2件以上が要る・転載照合で取得できないページを除いた結果）")
            # ★止めない★（2026-09-15・上と同じ理由）
    # 取得失敗以外の照合不能（想定外）は従来どおり全体を止める
    for p_ in lin.get("problems") or []:
        if not any(p_.startswith(u) for u in _lin_failed):
            got["problems"].append(f"転載照合を実施できません: {p_[:120]}")
    # ★★転載の疑いは「1票にまとめる」★★（2026-09-18・Codexの指摘・自分で再現した）
    #   ★直す前★＝この疑いは `problems` に文字を足すだけで、
    #   ★実際に止めていたのは公開の名簿（BLOCKING）だけ★だった。
    #   名簿から外した瞬間、★同じ誤りを写した2ページが
    #   「独立した2出典」として通る★状態になっていた
    #   （`source_lineage.independent()` は登録簿に書かれていない転載を知らない）。
    #   ★機種まるごと止めるのは戻さない★＝それが2か月止めた形。
    #   ★その組の片方だけを材料と票から外す★＝写しなので値は同じ。
    #   ★どちらを残すかは決め打ち（名前の小さいほう）★＝意味の判断をしない。
    #   ★2AIには必ず聞く★＝本当に転載か／登録簿に系列として書くべきか。
    _mrg = merge_transcription(lin.get("suspects") or [],
                               got["urls"], looks, slug)
    got["problems"] += _mrg["problems"]
    # ★★メーカー表記の質問に相乗りさせない★★（2026-09-18・Codexの指摘）
    #   ★直す前は `maker_questions` へ足していた★ので、台帳の本文が
    #   「maker_identity_cache へ控えてください」と案内し、
    #   質問文（「登録簿に系列を書いてください」）と食い違っていた。
    got.setdefault("lineage_questions", []).extend(_mrg["questions"])
    for u in _mrg["dropped"]:
        _log(f"  （転載の疑い・1票にまとめるため票と材料から除外）{u}")
    got["urls"] = _mrg["urls"]
    looks = _mrg["looks"]
    mv = _mc.agree(looks)
    # ★★型式名の食い違いは、2AIが同じ機種と控えたときだけ止めない★★（2026-12-03・ゼーガペインETR）
    #   ★直す前★＝書き方の違い（後ろを省いた型式名）でも「別の機種の資料が混ざっている」として止まり、
    #   2AIが同じ機種と決めても答えを控える口が無かった。★機械は同じかを決めない★（model_code_same）。
    if not mv.get("adopted") and mv.get("state") == "CONFLICT" and model_code_conflict_waived(slug, looks):
        _log("  （型式名の書き方が名鑑ごとに違うが、2AIが同じ機種と控えてある）"
             + str(mv.get("why", ""))[:160])
        mv = {"model_code": None, "adopted": False, "state": "WAIVED_SAME",
              "why": "名鑑ごとの型式名の書き方の違い（2AIが同じ機種と判断済み）"}
    elif not mv.get("adopted") and mv.get("state") == "CONFLICT":
        mv = dict(mv, why=str(mv.get("why", ""))[:160]
                  + "／同じ機種なら2AIが model_code_same.py --apply で控える")
    got["model_code"] = mv.get("model_code")
    # ★採用値と観測値を分ける★（2026-08-09・依頼130 P1-2）
    #   型式を載せているのは P-WORLD だけなので、独立2出典はそろわない。
    #   記事には出さない（＝採用しない）が、**取り違えを防ぐ検査には使う**。
    got["observed_model_code"] = (mv.get("model_code")
                                  or mv.get("observed_model_code"))
    got["observed_model_hosts"] = (mv.get("hosts")
                                   or mv.get("observed_hosts") or [])
    # ★名鑑2票一致の登場年月★（2026-08-02・Codex47回目に条件つきで承認）
    #   使ってよいのは「型式が一致した、同定検査を全部通った同じ2名鑑」の
    #   月が一致した時だけ。公式が年月を画像でしか出さない社（山佐）のため。
    if mv.get("adopted"):
        _hosts = set(mv.get("hosts") or [])
        _months = {r.get("release_hint") for r in looks
                   if r.get("release_hint")
                   and r["url"].split("/")[2].lower().removeprefix("www.")
                   in _hosts}
        if len(_months) == 1 and len([
                r for r in looks if r.get("release_hint")
                and r["url"].split("/")[2].lower().removeprefix("www.")
                in _hosts]) >= 2:
            got["directory_release"] = _months.pop()
    if not mv["adopted"]:
        got["problems"].append("型式名: " + str(mv.get("why", ""))[:260])
    # ★型式の2票が成立した時だけ、使わなかった名鑑の問題を記録に落とす★
    if mv.get("adopted"):
        for m_ in unused_msgs:
            _log(f"  （使わない名鑑）{m_}")
    else:
        got["problems"] += unused_msgs
    # ★採用した型式名の規格印も照合する★（2026-08-02・Codex24回目の助言で実装）
    #   規格の印が無い題（同名の旧機種のページ）が2名鑑でそろうと、
    #   旧機種の型式・スペックで新台の記事を作れてしまう。
    #   L/S世代の型式名は頭に同じ印を持つので、照合できるまで採用しない。
    #   新台の正しいページが名鑑に載れば自然に解ける＝待てば直る（打ち切りは60日）。
    # ★型式名の印は専用の判定で読む★（2026-08-02・Codex54回目。
    #   題名用の _gen_mark だと実在のBT型式「LB/タコスロBD」が印なしになる）
    _want_gen = _mc._gen_mark(name)
    # ★検査は観測値で行う★（2026-08-09・依頼130 P1-2）
    #   採用値（独立2出典）だけを見ていたので、型式が1つしか無い新台では
    #   規格印の矛盾も重複も検査できていなかった＝取り違えを防ぐ入力が消えていた。
    _obs = got.get("observed_model_code")
    if _obs and _want_gen and _mc.model_gen_mark(_obs) != _want_gen:
        got["problems"].append(
            f"型式名の規格印が確認できません（機種は{_want_gen}版なのに、"
            f"型式名「{_obs}」に{_want_gen}の印がありません。"
            "同名の旧機種のページを見ている可能性）")
        got["model_code"] = None
        got["observed_model_code"] = None
    elif _obs and not _want_gen:
        # ★公式名にL/Sが無い社は現に在る★（2026-08-02・Codex43回目。
        #   北電子の公式名は「マイジャグラーVI」でP-WORLDの型式は
        #   「SマイジャグラーVI KK」＝一律の人送りだと実在の新台を出せない）
        #   型式名そのものに規格の印（L/S）があれば、独立2票の印を信じて通す。
        #   印の無い型式名だけ人の確認へ（規格を機械で確定できないため）。
        _code_gen = _mc.model_gen_mark(_obs)
        if _code_gen in ("L", "S"):
            _log(f"  公式名に規格印なし。型式名の印（{_code_gen}）で照合: {_obs}")
        else:
            got["problems"].append(
                f"型式名: 機種の規格（L/S）が公式名「{name[:30]}」からも"
                f"型式名「{_obs}」からも読めません"
                "（人が確認してください）")
            got["model_code"] = None
            got["observed_model_code"] = None
    def _read(mod, jp):
        """器ごとに全ページを読み、★使えなかったページの理由を必ず残す★

        （2026-07-31・自分で再現）以前はページ単位の不採用理由を捨てていたので、
        「本文にCZが6つあるのに3つしか採れなかった」ような取りこぼしが
        誰にも伝わらないまま、材料だけが減っていた。
        """
        pages = [mod.read_page(u, name, expected_maker=maker,
                              grant=_grant, page=_pages.get(u),
                              dmm_identity=_ident_for(u))
                 for u in got["urls"]]
        for pg in pages:
            if not pg.get("ok"):
                got["problems"].append(
                    f"{jp}: {pg['host']} を使えませんでした（{pg.get('reason', '')[:90]}）")
        # ★DMM単独の例外の文脈を渡す★（空なら今までどおり独立2票のみ）
        return mod.compare(pages, ctx=_adopt_ctx)

    # ★★「確かめられなかった相手」は、材料を読む直前に数え直す★★
    #   （2026-09-20・運営者の判断＝C案）
    #   ★入口で数えた値のままだと古い★＝同定・メーカー照合・転載照合で
    #   外れた分は、ここまで来て初めて確定する。
    #   ★読めた相手が「調査中」なのは止める理由にしない★＝
    #   止めるのは「控えに在るのに索引へ出ていない」「読めなかった」だけ。
    if _adopt_ctx:
        _o2, _w2 = _ab.other_sources_known(slug, got["urls"],
                                           unread=got.get("unread"))
        _adopt_ctx["other_sources_known"] = bool(_o2)
        _adopt_ctx["other_sources_why"] = _w2
        if _o2:
            _log(f"  ★単独確認の例外は使いません★: {_w2[:120]}")
    got["material"] = _read(_sl, "基本スペック")
    # ★型式名の正本は mv（独立2票）★（2026-08-02・Codex29回目）
    #   基本スペック側は文字列の完全一致で拾うため、空白差があると採用されず、
    #   記事と identity に型式名が入らず、型式の重複検出からも漏れていた。
    if got["model_code"]:
        got["material"]["adopted"]["model_code"] = {
            "value": got["model_code"],
            "sources": list(mv.get("hosts") or [])}
    elif got.get("observed_model_code"):
        # ★1出典しか無い型式は「観測値」として残す★（2026-08-09・依頼130 P1-2）
        #   記事には出さない（採用しない）が、あとから
        #   「どの型式のページを見て作ったか」を追えるようにする。
        got["material"]["observed_model_code"] = {
            "value": got["observed_model_code"],
            "sources": list(got.get("observed_model_hosts") or []),
            "_note": "1出典のみ。記事には出さず同定にだけ使う",
        }
    # ★天井は一式で採る★（値だけ先に載せない）
    # ★天井はCZ名の突き合わせつきで採る★（2026-08-06）
    #   出典によって「CZ」と書く所と「関所チャレンジ」と書く所がある。
    #   ★独立2出典が『CZ＝その名前』と書いている時だけ★同じ物として扱う。
    _cl_pages = [_cl.read_page(u, name, expected_maker=maker,
                               grant=_grant, page=_pages.get(u),
                               dmm_identity=_ident_for(u))
                 for u in got["urls"]]
    for _pg in _cl_pages:
        if not _pg.get("ok"):
            got["problems"].append(
                f"天井: {_pg['host']} を使えませんでした（{_pg.get('reason','')[:90]}）")
    got["material"]["ceilings"] = _cl.compare(
        _cl_pages,
        # ★CZ名の確認にも同じ文脈を渡す★＝本体だけ通すと
        #   「天井は採れるがCZ名に寄せられない」半端な状態になる
        cz_names=_cl.verified_cz_names(_cl_pages, ctx=_adopt_ctx),
        ctx=_adopt_ctx)
    for nt in got["material"]["ceilings"]["need_third"]:
        got["problems"].append(f"{nt['jp']}: {nt['why']}")
    # ★★保留の天井に液晶／実の但し書きがあれば、候補ごとに2AIへ聞く★★（2026-12-09・Codex review374 の3）
    try:
        _cs_done = frozenset(_cv.for_slug_checked(slug))
        import ceiling_dismiss as _cd_cs
        _cs_dis = dict(_cd_cs.dismissed(slug))
    except Exception:                                    # noqa: BLE001
        _cs_done, _cs_dis = frozenset(), {}              # ★控えが読めなければ聞く側に倒す★
    # ★読み違いと控えた天井は材料から外す★（review381 の4）
    for _dd in drop_dismissed_adopted(got["material"]["ceilings"], _cs_dis):
        _log(f"  天井: 2AIが読み違いと控えた {_dd} を材料から外しました")
    got.setdefault("read_questions", []).extend(
        counter_split_questions(got["material"]["ceilings"]["need_third"], _cs_done, _cs_dis))
    # ★★値は読めたが恩恵が分からない天井は、必ず2AIへ聞く★★
    #   （2026-09-27・台帳#717・Codexの指摘3）
    #   ★黙って落とすと、回数は読めているのにその天井が永久に欠落する★
    #   （スルー天井は読み取りが恩恵を採れないので、必ずここへ来る）。
    #   ★出口は既にある合流口を使う★（`read_questions` → `_deliver_read_questions`）
    #   ＝`ask_2ai` は後段で丸ごと作り直されるので、そこへ直接足しても消える。
    got.setdefault("read_questions", []).extend(
        missing_benefit_questions(unanswered_benefit_rows(
            slug, got["material"]["ceilings"].get("missing_benefit") or [])))
    # ★ATの仕様はモードごとに★（純増を混ぜたら誤情報）
    got["material"]["at_specs"] = _read(_at, "ATの仕様")
    # ★CZは名前ごとに★（どのCZの期待度か分からないと誤情報）
    got["material"]["czs"] = _read(_cz, "CZ")
    for nt in got["material"]["czs"]["need_third"]:
        got["problems"].append(f"CZ「{nt['name']}」: {nt['why']}")
    # ★CZらしいのに採れなかった語は必ず報告する★（載せない判断には使わない）
    #   前兆ステージや文中の普通名詞も混じるため、機械では選り分けられない。
    un = got["material"]["czs"].get("unresolved") or []
    if un:
        got["problems"].append(
            "CZかもしれないが採れなかった語: " + "・".join(un[:6]))
    for c in got["material"]["czs"]["adopted"]:
        if c.get("rate_disputed"):
            got["problems"].append(f"CZ「{c['name']}」の期待度: 出典で書き方が異なります")
        if c.get("games_disputed"):
            got["problems"].append(f"CZ「{c['name']}」の継続G数: 出典が食い違っています")
    for nt in got["material"]["at_specs"]["need_third"]:
        jp = "メインAT" if nt["mode"] == "MAIN_AT" else "上位AT"
        got["problems"].append(f"{jp}の仕様: {nt['why']}")
    # ★★2AIへ渡す「読む先」は、その機種のページ全部★★
    #   （2026-09-08・運営者の指示「当たり前に全部見ろよって話」）
    #   ★直す前は本体のURLしか渡していなかった★ので、
    #   狙い目・期待値・ヤメ時（＝名鑑によっては下位ページにしかない）が
    #   読まれず、「当サイトの狙い目」が全機種で空欄のままだった。
    #   ★取りに行く回数は増えない★＝下位の一覧は、
    #   もう取ってある本体のHTMLから読む。
    #   ★材料の読み取りには使わない★＝抽出器は今までどおり本体だけを見る
    #   （下位には設定判別など別の話題の数字があり、混ぜると取り違える）。
    #   ここで増やすのは「2AIが読む先」だけ。
    got["all_urls"], _url_bad = _collect_all_urls(
        got.get("urls") or [], _pages, _log)
    # ★読めなかったことは材料の問題として残す★（2026-09-08・Codexの指摘5）
    #   ここに入れると2AIへの問いにも出る＝「全部読んだ前提」にさせない。
    got["problems"] += _url_bad
    # ★★「全部そろった」は、失敗が1件も無いときだけ★★
    #   （2026-09-08・Codexの指摘1）
    #   ★直す前は「URLが1本でもあれば全部」と数えていた★＝
    #   `_collect_all_urls` は失敗しても本体URLは返すので、
    #   本文なし・上限超過・設定読取失敗でも「全部」になっていた。
    #   ＝直したはずの「嘘の『読む先（全部）』」がそのまま出ていた。
    # ★★取れなかったページも「読めていない」に数える★★
    #   （2026-09-08・Codexの指摘）
    #   ★直す前★＝取得失敗・転送のページは、ここへ来る前に
    #   `got["urls"]` から外れているので、この判定に**届かなかった**。
    #   ＝名鑑3件のうち1件が取れなくても「読む先（全部）」と書いていた。
    #   ★メーカー欄の不一致で外したページは数えない★＝
    #   あちらは「別の機種のページだから読ませない」という正しい除外で、
    #   読めていないわけではない（混ぜると、正しく除外した機種まで
    #   ずっと「全部ではありません」と言い続ける）。
    got["all_urls_complete"] = not _url_bad and not got.get("unread")
    mat = got["material"]
    _log(f"材料集め終了: {name} / 型式={got.get('model_code')} "
         f"採用={len(mat.get('adopted') or {})}項目 "
         f"天井={len((mat.get('ceilings') or {}).get('adopted') or [])}件 "
         f"AT={len((mat.get('at_specs') or {}).get('adopted') or [])}件 "
         f"CZ={len((mat.get('czs') or {}).get('adopted') or [])}件 "
         f"／問題{len(got['problems'])}件")
    for p in got["problems"]:
        _log(f"  ・{p[:140]}")
    return got


# ★あとで載る見込みがある理由★（待ち行列に入れて毎日やり直す）
#   2026-07-31・実データで見つけた穴:
#   メーカー公式で先に見つけた新台は、名鑑にまだページが無くて止まる。
#   ところが公式URLは「既知」として記録されるので、翌日はもう新台に出ない。
#   ＝**早く見つけた機種ほど取りこぼす**（鮮度を上げる目的と正反対だった）。
RETRYABLE = ("名鑑の個別ページが", "HEALTHY_NO_MATCH", "CATALOG_UNHEALTHY",
             "取得できません", "を使えませんでした", "1つの出典にしかありません",
             "採用できた材料がありません",
             # ★公式がまだ書いていないだけ＝明日には書かれうる★（Codex16回目）
             # ★classify が出す文言そのまま★（似せて書いて一致していなかった）
             "登場年月を書いていません", "登場年月が書かれていません",
             "公式ページから機種名を取れません", "機種名を取れません",
             # ★型式名は導入前には無いのが普通★（2026-07-31・Codex21回目）
             #   「まだ載っていない」を「食い違う」と同じ扱いにしていたので、
             #   明日には載るかもしれない新台を初回で捨てていた。
             "型式名がまだどの名鑑にも載っていません",
             "型式名が1つの名鑑にしか載っていません",
             # ★旧機種のページしか無い間は保留＝新台のページが載れば解ける★
             "型式名の規格印が確認できません",
             # ★一時的な転送は戻れば解ける★（Codex34回目）
             "へ転送されました",
             # ★メンテ・拒否画面は待てば解ける★（Codex36〜37回目。36回目で
             #   足すと言って足し忘れ、永久理由のままだった）
             "読める状態ではありません",
             # ★更新の途中の食い違いも待てば解ける★（Codex47回目）
             "一覧で食い違っています",
             # ★名簿に別名を足せば解ける★（Codex51回目）
             "名鑑のメーカー欄を名簿で解決できません",
             # ★2AIが同じ機種と控えれば解ける★（2026-12-03・model_code_same）＝
             #   直す前は「やり直しても意味がない」側で待ち行列から外れ、控えても新台が戻らなかった
             "名鑑ごとに型式名が食い違っています")
# ★やり直しても意味がない理由★（待たずに台帳へ）
NOT_RETRYABLE = ("既に登録されている疑い", "公式ページと名前が一致しません",
                 "転載の疑い", "AMBIGUOUS_CANDIDATES",
                 # ★何度見ても変わらない／人が見るべきもの★（Codex16回目）
                 "すでに扱っている機種です", "パチスロのページに見えません",
                 "登場年月が新台の範囲外です", "同じURLの機種名が変わりました",
                 "メーカーが名簿にありません", "の場所ではありません",
                 "登場年月が公式と違います")


def retry_later(problems: list) -> bool:
    """あとでやり直す価値があるか。★意味の無い待ちはしない★"""
    if any(any(w in p for w in NOT_RETRYABLE) for p in problems):
        return False
    return any(any(w in p for w in RETRYABLE) for p in problems)


# ★「ページが読めない」失敗だけを障害として数える★（2026-08-04・Codex65〜66回目）
#   年月未掲載などページ自体は読めた理由と混ぜない（隔離の判定を歪めないため）。
#   ★classify が実際に返す形に合わせる★（Codex66回目の指摘1。
#     SSL・通信失敗は _get の WatchError がそのまま理由になる＝
#     「取得できません（URLError）: url」「取得できません（HTTP 503）: url」
#     「HTTP 404: url」「ページが大きすぎます: url」。
#     「公式ページが読める状態ではありません」は HTTP 200 の障害画面の形）
_OUTAGE_PREFIXES = ("公式ページが読める状態ではありません",
                    "取得できません（", "HTTP ", "ページが大きすぎます")

# ★復旧夜に個別ページを読みに行く上限（メーカーごと・一晩）★（Codex67回目）
#   行列投入の上限（moved）だけだと、部分復旧＝残りが障害中の夜に
#   143件へ全部取得しに行ってしまう（障害中サイトへの負荷と最大143×timeoutの
#   実行時間）。読みに行く件数そのものにも別のカウンタで上限を置く。
#   20件＝一晩の見張りが各社の一覧を読む規模と同程度で、144件の隔離でも
#   約1週間で排出できる折り合いの値。
RECLASSIFY_FETCH_PER_NIGHT = 20


def _is_outage(reasons: list) -> bool:
    return any(str(x).startswith(_OUTAGE_PREFIXES) for x in reasons)



# ★書き込みを止める理由★（Codex指摘3・自分で再現を確認）
#   以前は problems を文字列で並べるだけで、**中身を見ずに書き込めた**。
#   機種の同定に関わる問題が1つでもあれば、材料が採れていても書かない。
# ★メーカー照合の控えを読めないことの符丁★（2026-09-15・CodexのP0）
#   ★文言ではなく符丁で止める★＝説明の言い回しを直しただけで
#   関門が静かに外れるのを防ぐ。
MAKER_CACHE_UNREADABLE = "MAKER_CACHE_UNREADABLE: "

BLOCKING = (
    # ★★★ここに入れてよいのは3つだけ★★★（2026-09-18・運営者の方針）
    #   ＞ 決まった機種の決められた項目を２AIで調べて突き合わせて結論を出すだけ
    #   ＞ 逆　2AIで不都合が起きれば機械的な要素を入れるんだよ
    #   ＞ 過去に作った機械的なルールは全て無視してもいいくらいだよ
    #   ①外の世界の制約（規約で取れない・そもそも取れない）
    #   ②言うだけでは通らないことの照合（逐語がページに実在するか）
    #   ③公開物が成り立たないこと
    #
    # ★★外したもの（機械が意味を判定していたもの）★★
    #   型式名の食い違い／規格印（L/S）／公式ページと名前が一致しない／
    #   メーカーが名簿にない／メーカー名簿を読めない／メーカーが指定されていない／
    #   登場年月が公式と違う／公式ページに登場年月が無い／
    #   名鑑が見張れていない／公式の場所が名簿にない／
    #   一覧で食い違う／転載の疑い／転載照合を実施できない／
    #   候補が複数で決められない（AMBIGUOUS_CANDIDATES）／
    #   名鑑の索引が不調（CATALOG_UNHEALTHY）／登場年月が新台の範囲外
    #   ★どれも「このページはこの機種か」の判断★＝2AIの仕事。
    #   ★外しても読者は守られる★＝
    #     ・材料に使うページの採否は2AIが決める（答えが無ければ**その晩は使わない**）
    #     ・値ごとの採否は独立2出典（`adoption_basis` / `source_lineage`）
    #     ・根拠の無い値は `build_new_article.require_basis()` が公開を断る
    #     ・材料が1件も無ければ `usable_material` が空になり記事を作らない
    #   ★直す前は、どれか1つが立つと機種まるごと止まっていた★＝
    #   他の出典が健全でも記事にならず、**2か月以上1件も公開できなかった**。
    #
    # ①外の世界の制約
    "公式ページを取得できません",      # そもそも取れない
    "読める状態ではありません",        # メンテ画面など
    "へ転送されました",                # 別のページへ飛ばされた
    "トップページへ転送されました",
    # ②言うだけでは通らないことの照合
    "CONFIRMED_VALUES_UNREADABLE",     # 2AIの確定値の控えが読めない
    MAKER_CACHE_UNREADABLE,            # 2AIが「使わない」と決めた控えが読めない
    # ③公開物が成り立たない
    "既に登録されている疑い",          # 同じ機種を二重に作らない
    # ★★この2つだけは残す★★＝間違えたときに**読者へ別の機種が出る**
    #   （2026-09-18・Codexの助言＝誤同定の被害が大きいものは最後に移す）
    #   ★どちらも今日止まっていた原因ではない★（実測：6件中0件）ので、
    #   残しても進みは変わらない。
    "パチスロのページに見えません",         # パチンコ機をパチスロとして出さない
    "名鑑ごとに型式名が食い違っています",   # 別機種の資料が混ざっている
)


# ★どの一覧を読むか★（自己テストが本番を書き換えないように差し替えられる）
#   （2026-08-11・依頼157のP1）以前は自己テストが本番の machines.json を
#   偽データや壊れたJSONで**直接上書き**していた。通常終了なら戻すが、
#   強制終了や電源断で偽データが残る。実行中に別処理が読めば壊れた状態も見える。
MACHINES_PATH = os.path.join(BASE, "assets/data/machines.json")


def _machine_class(slug: str) -> str:
    """コミット文に書くための区分（読めなければ「区分不明」）。"""
    try:
        ms = _sj.read_json(MACHINES_PATH, expect=(dict, list))
        ms = ms["machines"] if isinstance(ms, dict) else ms
        for m in ms:
            if m.get("slug") == slug:
                return _pdz.machine_class(m)
    except Exception as e:                # noqa: BLE001
        # ★止めないが、原因は残す★（2026-08-05・Codex99回目。
        #   握りつぶすと「区分不明」になった理由が誰にも分からなかった）
        _log(f"  コミット文の区分を読めません（{type(e).__name__}: {e}）")
    return "区分不明"


# ★同定できなかった、という印★（2026-08-12・依頼166のP0）
#   止める判定は「決まった文言が入っているか」で見ている。
#   新しい同定（P-WORLD）の文言は当然そこに無いので、
#   **同定が失敗しても公開が止まらなかった**（実際に確かめた）。
#   文言を足していく形は、経路が増えるたびに同じ穴が開く。
#   ★同定の失敗にはこの印を必ず付ける★＝文言に関係なく止まる。
IDENTITY_FAILED = "★本人性を確かめられませんでした★"


def merge_transcription(suspects: list, urls: list, looks: list,
                        slug: str = "") -> dict:
    """★転載の疑いがある組を「1票」にまとめる★（2026-09-18・Codexの指摘）

    ★なぜ要るか（自分で再現した）★
      この疑いは `problems` に文字を足すだけで、★実際に止めていたのは
      公開の名簿（BLOCKING）だけ★だった。名簿から外した瞬間、
      ★同じ誤りを写した2ページが「独立した2出典」として通る★状態になった。
      `source_lineage.independent()` は**登録簿に書かれていない転載を知らない**
      ので、そこでも1票にまとまらない。

    ★機種まるごと止めるのは戻さない★＝それが2か月止めた形。
    ★その組の片方だけを材料と票から外す★＝写しなので値は同じ。
    ★どちらを残すかは決め打ち（名前の小さいほう）★＝意味の判断をしない。
    ★2AIには必ず聞く★＝本当に写しか／登録簿に系列として書くべきか。

    返すもの: problems / questions / urls / looks / dropped
    """
    def _host_of(u):
        return str(u).split("/")[2].lower().removeprefix("www.")

    out = {"problems": [], "questions": [], "dropped": [],
           "urls": list(urls or []), "looks": list(looks or [])}
    drop_hosts = set()
    for sp in suspects or []:
        out["problems"].append(
            f"転載の疑い: {sp['a']} と {sp['b']} の本文が {sp['ratio']:.0%} 一致"
            f"（登録簿に系列が書かれていません）")
        keep, drop = sorted([str(sp["a"]), str(sp["b"])])
        drop_hosts.add(drop)
        out["questions"].append({
            "key": f"lineage:{slug}:{keep}|{drop}",
            "text": ("★この2つは同じ出どころですか★／"
                     f"{keep} と {drop} の本文が {sp['ratio']:.0%} 一致しています／"
                     f"いまは安全側に倒して {drop} を材料と票から外し、"
                     f"{keep} だけを1票として数えています／"
                     "★本当に写しなら、登録簿（source-registry）に系列として"
                     "書いてください★＝以後は毎回1票として数えられます／"
                     # ★★「別々に取材しただけ」は聞かない★★（2026-09-18・Codexの3回目）
                     #   ★直す前は手がかりを挙げてくださいと聞いていた★のに、
                     #   台帳の本文には「その答えは採りません」と書いてあった＝
                     #   受け取る側に正反対の指示が同時に届いていた。
                     "★『別々に取材しただけ』という答えは採りません★＝"
                     "実測では、独立した名鑑どうしの一致率は0%です"),
        })
    if not drop_hosts:
        return out
    out["dropped"] = [u for u in out["urls"] if _host_of(u) in drop_hosts]
    out["urls"] = [u for u in out["urls"] if _host_of(u) not in drop_hosts]
    out["looks"] = [r for r in out["looks"]
                    if _host_of(r.get("url") or "") not in drop_hosts]
    return out


def solo_ctx_wiring_problems() -> list:
    """★「確かめられなかった相手」を、材料を読む直前に数え直しているか★

    ★なぜ要るか（2026-09-20・C案）★＝入口で数えた値のままだと、
    同定・メーカー照合・転載照合で外れた分が反映されない。
    ★`_gather` は通信するので通しの試験が置けない★ので、配線だけを見る。
    ★これは「文字が在るか」の検査★＝判定そのものは
    `adoption_basis --selftest` が見る。
    """
    import inspect
    src = inspect.getsource(_gather)
    want = ('unread=got.get("unread")',
            '_adopt_ctx["other_sources_known"] = bool(_o2)',
            'got["material"] = _read(')
    out = [f"材料集めの本体に「{w}」がありません（単独確認の数え直しの配線）"
           for w in want if w not in src]
    # ★順番まで見る★＝数え直しが材料を読むより後ろだと、意味がない
    if not out:
        if src.index('unread=got.get("unread")') > src.index(
                'got["material"] = _read('):
            out.append("数え直しが、材料を読むより後ろにあります"
                       "（読む時点では古い値が使われます）")
    return out


def transcription_wiring_problems() -> list:
    """★材料集めの本体が、本当に1票へまとめているか★（罠③）

    ★これは「文字が在るか」の検査★＝動く証拠は `merge_transcription` の試験。
    ここが見ているのは「気づかずに配線を外していないか」だけ。
    ★なぜ要るか★＝関数だけの試験は、呼び出し行を消しても緑のまま。
    `_gather` は通信するので、通しで動かす試験を置けない。
    """
    import inspect
    src = inspect.getsource(_gather)
    want = ('merge_transcription(', 'got["urls"] = _mrg["urls"]',
            'looks = _mrg["looks"]',
            # ★問いはメーカー表記の入れ物に相乗りさせない★（記録先が違う）
            'got.setdefault("lineage_questions", []).extend(')
    out = [f"材料集めの本体に「{w}」がありません（転載を1票にまとめる配線）"
           for w in want if w not in src]
    run = inspect.getsource(run_one)
    # ★「入れ物がある」だけでは足りない★＝中身を受け取っているかまで見る
    #   （`out["lineage_questions"] = []` と書かれたら問いは誰にも届かない）
    for w in ('out["lineage_questions"] = list(got.get("lineage_questions")',
              'for _q in out["lineage_questions"]:',
              'code="ASK_2AI_LINEAGE"'):
        if w not in run:
            out.append(f"新台の出口に「{w}」がありません"
                       "（同じ出どころかの問いが届かない・記録先が違う）")
    return out


def blocking_problems(problems: list) -> list:
    """★書いてはいけない理由だけを取り出す★（新台追加も更新も同じ判定を使う）

    2026-08-05・Codex102回目: 更新側がこれを見ておらず、
    転載の疑いなど「材料は返るが公開してはいけない」場合を素通りしていた。
    """
    return [p for p in problems
            if IDENTITY_FAILED in p or any(w in p for w in BLOCKING)]


def _blocking(problems: list) -> list:
    return blocking_problems(problems)




# ★同定に使った一覧HTMLの保管場所★（リポジトリの外・上書きしない）
EVIDENCE_DIR = os.path.join(
    os.path.expanduser("~"), "Documents", "uchidokoro", "identity_evidence")


def _save_evidence(html: str, ev: dict) -> str:
    """同定の根拠にした一覧HTMLを、指紋の名前で確かに保管する。

    ★なぜ要るか（2026-08-04・Codex93回目の指摘8）★
      記事に残していたのは指紋（sha256）だけで、**元のHTMLはどこにも無かった**。
      あとから「本当にこのカードだったのか」を誰も確かめられない
      ＝証跡として成立していない。指紋を名前にして保管し、
      記事には **その場所とカード番号** を残す。

    ★保管できなければ空を返す＝その機種は公開しない★
      （2026-08-04・Codex94回目の指摘4。私は「指紋が残るから続けてよい」と
        考えたが、一覧が更新されれば同じHTMLは二度と手に入らず、
        指紋だけでは何も確かめられない＝証跡なしで公開したのと同じ。
        その晩は公開せず待ち行列に残し、翌日やり直す）

    ★書き途中の壊れたファイルを「保管済み」と思い込まない★
      いったん別名で書き、**中身から指紋を計算し直して一致した時だけ**置く。
      既にある場合も中身を読んで指紋を確かめる。

    ★必ずバイト列のまま扱う★（2026-08-04・Codex95回目の指摘2。実物で確かめた）
      文字として書くとWindowsでは改行が 
 に変換され、
      **ファイル名の指紋と、そのファイルの実バイトの指紋が食い違っていた**。
      あとから普通に sha256 を取った人が「別物だ」と判断してしまうので、
      書くのも読むのもバイナリにして、実バイトで照合する。
    """
    digest = str(ev.get("list_html_sha256") or "").split(":")[-1]
    if not digest:
        _log("  同定の根拠の指紋がありません")
        return ""
    fp = os.path.join(EVIDENCE_DIR, f"{digest}.html")
    ok_ref = f"identity_evidence/{digest}.html #card{ev.get('card_index')}"
    raw = (html or "").encode("utf-8")
    tmp = ""
    try:
        os.makedirs(EVIDENCE_DIR, exist_ok=True)
        if os.path.exists(fp):
            if _sha_bytes(io.open(fp, "rb").read()) == digest:
                ev["saved_path"] = fp
                return ok_ref
            _log("  保管済みの根拠が壊れています（書き直します）")
        tmp = fp + f".tmp{os.getpid()}"
        with io.open(tmp, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        if _sha_bytes(io.open(tmp, "rb").read()) != digest:
            _log("  根拠を書いた結果が元と一致しません（保管しません）")
            return ""
        os.replace(tmp, fp)
        tmp = ""
        ev["saved_path"] = fp
        return ok_ref
    except Exception as e:                # noqa: BLE001
        _log(f"  同定の根拠を保管できません（{e}）")
        return ""
    finally:
        # ★書き途中のファイルを残さない★（Codex95回目の指摘3。
        #   fsync や os.replace で失敗した場合も片付ける）
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _sha_bytes(b: bytes) -> str:
    import hashlib
    return hashlib.sha256(b or b"").hexdigest()


def _evidence_ref(vo: dict) -> str:
    """記事に残す証跡の指し先（一覧カード同定でない時は空）。"""
    ev = vo.get("identity_evidence") or {}
    if not ev:
        return ""
    # ★証拠は binding ごとに形が違う★（2026-08-12・依頼166のP1）
    #   一覧カード用の形で組み立てると、P-WORLDの証拠は
    #   存在しないカード番号を指す文字列になり、あとから確かめられない。
    if ev.get("kind") == "DMM_MACHINE_PAGE":
        # ★DMMには検定番号が無い★ので、型式・メーカー・導入日で指す。
        #   型式も未導入の新台には無いので「未掲載」と書く（空にしない）。
        return "dmm:%s 型式=%s メーカー=%s 導入=%s 確認日=%s" % (
            ev.get("dmm_machine_id", ""),
            ev.get("model_code") or "未掲載", ev.get("maker", ""),
            ev.get("release", ""), ev.get("checked_at", ""))
    return str(ev.get("evidence_ref")
               or (ev.get("list_html_sha256", "") + f" #card{ev.get('card_index')}"))



_PW_MACHINE_RE = re.compile(
    r"^https?://(?:www\.)?p-world\.co\.jp/machine/database/(\d{1,7})/?$")


def _slug_hint(url: str) -> str:
    """台帳のslug欄に入れる目印（機種IDが分かればそれ、無ければ site）。

    ★DMMのURLも見る★（2026-08-16・台帳#376）。移行前に公開した機種は
    slugが pw_ のままなので、増やせない対応表（slug_binding）で読み替える
    ＝台帳の目印が、実際に公開されているページのslugと一致する。
    """
    import slug_binding as _sb
    mid = _dmm_machine_id(url)
    if mid:
        want = "dmm_" + mid
        for old, new in _sb.LEGACY_BINDINGS.items():
            if new == want:
                return old              # 公開済みの機種は昔のslugのまま
        return want
    mid = _pw_machine_url(url)
    return ("pw_" + mid) if mid else "site"


def _pw_machine_url(url: str) -> str:
    """P-WORLDの機種ページなら機種IDを返す（違えば空）。"""
    m = _PW_MACHINE_RE.match(str(url or "").strip())
    return m.group(1) if m else ""


# ★止まった理由の符丁★（2026-08-22。★自由文を見張りに使わない★）
#   文言はいつでも書き換わるので、見張りが読むのは短い符丁だけにする。
#   ここに無い形は OTHER になる（＝符丁が増え続けない）。
_BLOCKER_CODES = (
    # ★★公開直前の関所で落ちた形を先に見る★★
    #   （2026-08-24の夜・台帳#474。★見張りが2晩、無害な理由を報告していた★）
    #   X-300は記事を作るところまで進み、公開直前の監査で止まったのに、
    #   材料集めの段階で出た「型式名がまだ載っていません」に先に当たって
    #   `MODEL_CODE_MISSING` と記録されていた。
    #   ＝★いちばん深くまで進んだ機種について、いちばん無害な理由を報告する★
    ("サイト監査", "BLOCKED_BY_SITE_AUDIT"),
    ("公開の関所", "BLOCKED_BY_PREPUSH_GATE"),
    # ★本人性確認で読んだ機種ページの日付を2AIに聞いた（Codex review438 の1）★
    ("RELEASE_ASK_2AI", "RELEASE_ASK_2AI"),
    # ★本人性確認で導入日が未定・延期と分かった（Codex review440 の1）★
    ("RELEASE_TBD", "RELEASE_TBD"),
    # ★初めての晩に新台の範囲外の日付が読めた（翌晩に2AIへ聞く・Codex review442 の1）★
    ("RELEASE_HOLD", "RELEASE_HOLD"),
    # ★★「読めなかった」をいちばん先に見る★★
    #   （2026-08-31・台帳#537／Codexの指摘で置き場所を直した）
    #   ★これが後ろにあると黙る★＝
    #   ページを取れなかった晩は「材料のページを取れません」と
    #   「名鑑の個別ページが0件しか残りません」が**同時に**足される。
    #   NOT_ENOUGH_DIRECTORIES も NO_MATERIAL も
    #   「導入がまだ先なら黙る」の対象なので、
    #   ★こちらが壊れている晩まで黙った★（29回失敗しても無音）。
    #   ★NOT_ENOUGH_DIRECTORIES は2つの意味を混ぜている★＝
    #     (a) まだ世に記事が無い（黙ってよい）
    #     (b) 見つけたページを取得失敗で失った（すぐ知らせる）
    #   読めなかったことが1件でも分かっているなら、そちらを先に採る。
    ("投稿欄を落としきれません", "SOURCE_SANITIZE_FAILED"),
    ("掃除のあとにも投稿欄", "SOURCE_SANITIZE_FAILED"),
    ("到達先が分かりません", "SOURCE_REDIRECTED"),
    ("材料のページを取れません", "SOURCE_FETCH_FAILED"),
    ("取得できません", "SOURCE_FETCH_FAILED"),
    ("名鑑の個別ページが", "NOT_ENOUGH_DIRECTORIES"),
    ("メーカー照合の控えを読めません", "MAKER_CACHE_UNREADABLE"),
    # ★★名鑑ページの採否を2AIに聞いている、は別の符丁★★（2026-10-04・Codex review215）＝
    #   番兵が導入前に黙るのはこれだけ。★メーカーの本物の異常（名簿を読めない・名簿に無い・
    #   食い違う・読めない）は先に拾って MAKER_UNRESOLVED のまま★（黙らせない）。
    ("メーカー名簿を読めません", "MAKER_UNRESOLVED"),
    ("メーカーが名簿にありません", "MAKER_UNRESOLVED"),
    ("メーカーが食い違います", "MAKER_UNRESOLVED"),
    ("メーカーを読めませんでした", "MAKER_UNRESOLVED"),
    ("メーカー欄を確かめられない", "MAKER_REVIEW_PENDING"),
    ("メーカー", "MAKER_UNRESOLVED"),
    ("採用できた材料", "NO_MATERIAL"),
    ("型式", "MODEL_CODE_MISSING"),
    ("取れません", "FETCH_FAILED"),
    ("担当", "NOT_TODAYS_TARGET"),
)


def _blocker_code(res: dict) -> str:
    """止まった理由を短い符丁にする。

    ★★「止めた理由」を先に見る★★（2026-08-24の夜・台帳#474）
      ★直す前は blocked と problems を混ぜて、先に当たった語を採っていた★。
      problems には材料集めの途中の注意書き（型式名がまだ無い等）が
      たくさん入るので、**公開直前で止まった機種ほど無害な符丁**になった。
      ＝見張りが「型式名が無いだけ」と報告し、本当の理由（監査で停止）が
        2晩埋もれた。
      → まず blocked（止めた理由そのもの）だけで探し、
        当たらなければ problems を見る。
    """
    def _pick(items) -> str:
        text = " ".join(str(x) for x in (items or []))
        if not text.strip():
            return ""
        for word, code in _BLOCKER_CODES:
            if word in text:
                return code
        return ""

    hit = _pick(res.get("blocked"))
    if hit:
        return hit
    hit = _pick(res.get("problems"))
    if hit:
        return hit
    text = " ".join(str(x) for x in
                    ((res.get("blocked") or []) + (res.get("problems") or [])))
    return "OTHER" if text.strip() else ""


def _verify_dmm(name: str, official_url: str, maker: str,
                release: str, expect_maker: str = "",
                release_is_cache: bool = False,
                require_recent: bool = True, my_tags=None) -> dict:
    """★DMMの機種ページで身元を確かめる★（2026-08-16・台帳#376）

    返す形は verify_official と同じ（呼ぶ側を変えないため）。
    ★メーカーも突き合わせる★＝名簿の表示名と、ページの表示名が同じか。
      ここを見ないと、別会社の機種を渡されたまま進んでしまう。

    ★機種名は「見出しから作らない」★
      DMMの見出しはSEOの飾りつきなので、機種名の正はカレンダー側。
      ここでは**渡された名前がそのページの機種を指しているか**だけを見る。

    ★型式名は無いことがある★（未導入の新台）。同定の芯は
      **機種ID＋機種名＋メーカー＋導入日**で、型式名はあれば足す。
    """
    import dmm_discover as _dd
    import dmm_machine as _dm
    out = {"problems": [], "release": ""}
    mid = _dmm_machine_id(official_url)

    def _ng(why: str) -> dict:
        out["problems"].append(f"{IDENTITY_FAILED} {why}")
        return out

    try:
        conf = _dd.maker_conf(maker)
    except Exception as e:                # noqa: BLE001
        return _ng(f"メーカー名簿を読めません: {e}")
    allow = [conf.get("name")] + list(conf.get("directory_names") or [])
    allow = [str(x) for x in allow if x]
    if maker and not allow:
        return _ng(f"メーカーが名簿にありません: {maker!r}")
    try:
        got = _dm.fetch(mid)
    except _dm.MachineError as e:
        # ★★導入日が「未定」・2AIが延期と記録した日付なら、ふつうの本人性の失敗と分けて返す★★（Codex review440 の1＝
        #   ふつうの失敗として返すと、夜の処理が「やり直しても変わらない」として待ち行列から外していた）
        if isinstance(e, _dm.ReleaseUndecided) and _dm.name_matches(str(getattr(e, "heading", "") or ""), name,
                                                                     my_tags=my_tags)[0]:
            out["release_undecided"] = str(getattr(e, "page_day", "") or "") or True
            out["page_read"] = {"dmm_machine_id": mid}
        # ★型のついた失敗なら、問いも一緒に返す★（2026-09-10・CodexのP0）
        _q3 = _rf.question_for(e)
        if _q3:
            out.setdefault("read_questions", []).append(_q3)
        return _ng(str(e)[:220])
    # ★自機種のタグを渡されたらそれを使う★（2026-11-09・型式名L…の機種。無ければ今までどおり名前から読む）
    ok, why = _dm.name_matches(got["heading"], name, my_tags=my_tags)
    if not ok:
        return _ng(f"機種名が機種ページと合いません: {why[:180]}")
    page_maker = str(got.get("maker") or "")
    if allow and not page_maker:
        # ★読めなかったことを、確かめたことにしない★（依頼167のP0）
        return _ng("機種ページのメーカーを読めませんでした")
    # ★最初に確かめた表示名があれば、そちらと完全一致させる★（依頼167のP1）
    want = [expect_maker] if expect_maker else allow
    if want and _dd._norm(page_maker) not in {_dd._norm(x) for x in want}:
        return _ng(f"メーカーが食い違います（期待: {'／'.join(want)} / "
                   f"機種ページ: {page_maker}）")
    out["release"] = got.get("release_date") or ""
    # ★機種名・メーカーの照合を通った＝この機種のページで読めた日付★（後の検査で落ちても、待ち行列には残す・Codex review441 の1）
    out["page_read"] = {"dmm_machine_id": mid, "release_date": out["release"],
                        "release_from_calendar": bool(got.get("release_from_calendar")),
                        "page_day_overruled": str(got.get("page_day_overruled") or "")}
    # ★渡された年月と食い違わないか★（★控えは照合しない★）
    #   ★機種ページが月までのときは月で比べる★（日は勝手に決めない）
    if release and not release_is_cache and out["release"]:
        if str(release)[:7] != out["release"][:7]:
            return _ng(f"登場年月が機種ページと違います"
                       f"（機種ページ={out['release']} / 渡された値={release}）")
    # ★★新台の範囲を見るのは、新台を見つける経路だけ★★（2026-10-01）
    #   育成（公開済みの機種の確かめ直し）は require_recent=False で呼ぶ。
    #   ★ここで常に止めていた★ので、導入2か月目から育成が毎朝止まっていた。
    if require_recent and out["release"] \
            and not _nw.is_recent(out["release"][:7]):
        return _ng(f"登場年月が新台の範囲外です（{out['release']}）")
    # ★機種名は渡された値（＝カレンダー側）を正とする★
    out["identity_name"] = name
    out["identity_binding"] = "DMM_MACHINE_PAGE"
    out["identity_evidence"] = {
        "kind": "DMM_MACHINE_PAGE",
        "dmm_machine_id": mid,
        "url": got.get("url") or official_url,
        "model_code": got.get("model_code", ""),
        # ★型式名が無いことは異常ではない★（未導入の新台には載らない）
        "has_model_code": bool(got.get("has_model_code")),
        "maker": page_maker,
        "release": out["release"],
        "release_precision": got.get("release_precision", ""),
        # ★機種ページは「未定」で、導入日はDMMの導入カレンダーから採った★（2026-11-11）
        **({"release_from_calendar": True} if got.get("release_from_calendar") else {}),
        # ★機種ページには日付があったが、2AIが延期と記録したのでカレンダーの日付で読んだ★（Codex review440 の2）
        **({"page_day_overruled": got["page_day_overruled"]} if got.get("page_day_overruled") else {}),
        "checked_at": __import__("datetime").date.today().isoformat()}
    _log(f"  DMMの機種ページで同定しました: {out['identity_name']} "
         f"/ 機種ID {mid} / {out['release']}"
         + ("" if got.get("has_model_code") else "（型式名はまだ載っていません）"))
    return out



# ★自己試験の最中か★（架空のURLを使うので同定元の縛りだけ外す）
#   ★本番で立つことはない★＝selftest() の中でだけ真にする。
#   ★規約の関所は外れない★＝あちらは new_machine_watch 側で別に見る。
_IDENTITY_SELFTEST = {"on": False}


def identity_url_problem(official_url: str) -> str:
    """★同定に使ってよいURLか★（だめなら理由・よければ空）

    （2026-08-16・依頼217の指摘2）
    ★規約の関所とは別の縛り★＝あちらは「通信してよいか」を決める。
    ちょんぼりすた・なな徹は**材料としては通信を許している**ので、
    そのURLを同定に渡すと関所は通してしまう。
    「機種の正体を決めてよいのはDMMの機種ページだけ」は業務上の決まりなので、
    ここで別に見る。★通信の前に断る★＝止まる前に取りに行かない。

    ★呼ぶ場所は3つ★ verify_official / fill_missing / 手で渡す入口
    """
    u = str(official_url or "").strip()
    if not u:
        return "機種ページのURLがありません"
    if _dmm_machine_id(u):
        return ""
    if _IDENTITY_SELFTEST["on"]:
        return ""                      # ★試験は架空のURLを使う★
    if _pw_machine_url(u):
        return ("P-WORLDのURLは使えません"
                "（利用規約でプログラムからの取得が禁止・台帳#376）")
    return (f"同定に使えるのはDMMの機種ページだけです: {u[:70]}"
            "／★出典の材料と、機種の正体を決める根拠は別です★")


def verify_official(name: str, official_url: str,
                    maker: str = "", release: str = "",
                    release_is_cache: bool = False,
                    expect_maker: str = "",
                    require_recent: bool = True, my_tags=None) -> dict:
    """★公式ページが本当にその機種か確かめる★（Codex指摘1・実際に再現した穴）

    以前は名前とURLを別々に受け取り、照合していなかった。
    そのため「機種Aの名前 ＋ 機種Bの公式URL」で、
    **中身が別機種の記事**を作れてしまった（実際に再現）。

    ★メーカーと登場年月も、渡された値を信じない★（2026-07-31・Codex16回目）
      この2つは `--maker` `--release` の入力のまま記事とページへ入っていた。
      メーカー名を間違えれば別会社の機種として、
      年月を間違えれば「いつ打てるか」を誤って読者に出せる。

    ★登場年月は「公式に書いてあるものを必ず取る」★（Codex17回目）
      渡された年月と照合するだけだと、**空で渡せば検査ごと飛ばせた**。
      さらに新台の範囲かも見る。見ないと、未登録の古い機種を
      「先行記事」として出せてしまう（`--name` の経路に穴があった）。

    返すのは {"problems": [...], "release": 公式に書いてある年月}。
    **記事に使うのは渡された値ではなく、この公式の値**。
    """
    out = {"problems": [], "release": ""}
    # ★P-WORLDの機種ページはそちらで確かめる★（2026-08-12・入口をここ一本にした）
    #   以降の検査は「メーカー公式のドメインか」を見るので、
    #   P-WORLDのURLは必ず弾かれる（実際に試して確認した）。
    #   機種ページ側は機種IDでの同定・種目・転送・派生機まで見ている。
    # ★DMMの機種ページ以外は、通信する前に断る★（依頼217の指摘2）
    _ng = identity_url_problem(official_url)
    if _ng:
        return {"problems": [f"{IDENTITY_FAILED} {_ng}"], "release": ""}
    # ★同定の正はDMM★（2026-08-16・台帳#376）
    if _dmm_machine_id(official_url):
        # ★最初に確かめた表示名があれば、そちらと完全一致させる★（台帳#335の項目5）
        return _verify_dmm(name, official_url, maker, release,
                           expect_maker=expect_maker, my_tags=my_tags,
                           release_is_cache=release_is_cache,
                           require_recent=require_recent)
    if _pw_machine_url(official_url):
        # ★入口で断る★（2026-08-16・依頼213）
        #   「通信で止まる」に頼ると、規約違反の一歩手前まで進んでしまう。
        #   手で --official-url を渡した時もここで止める。
        return {"problems": [f"{IDENTITY_FAILED} P-WORLDのURLは使えません"
                             "（利用規約でプログラムからの取得が禁止・台帳#376）"
                             "／★DMMの機種ページのURLを使ってください★"],
                "release": ""}
    # ★転送された先も検査する★（2026-08-02・Codex26回目）
    #   渡されたURLだけ見ていたので、メーカーAのURLが別の場所へ転送されると、
    #   転送先の中身をメーカーAの公式として通せた。
    #   メーカー照合は「実際に読んだ場所（最終URL）」に対して行う。
    #   ★先にこちらでリセットする★（試験の偽取得は到達先を書かないため、
    #     前の呼び出しの残り値を拾わないように）
    _fin = getattr(_nw, "LAST_FINAL_URL", None)
    if isinstance(_fin, dict):
        _fin["url"] = None
    try:
        # ★用途を名乗ってから取りに行く★（依頼218）
        #   ここは「そのページがこの機種か」を確かめる＝machine_identity。
        #   名乗りが無いと関所が例外を投げ、下の except が
        #   「取得できない」と読み替えて**静かに同定が落ちる**。
        with _nw.fetching("machine_identity"):
            html = _nw._get(official_url)
    except Exception as e:
        # ★取得できない時、同じ公式の一覧カードで確かめ直す★
        #   （2026-08-04・台帳#209、Codex92回目で条件つき承認）
        #   ★「取得できません」という理由を消すのではなく、
        #     名前・種目・登場年月を**一覧から取り直して同じだけ確かめる**★
        # ★失敗の中身まで見る★（2026-08-04。_get の文言は
        #   「取得できません（URLError）」までしか書かないので、
        #   例外の連鎖をたどらないと証明書エラーだと分からなかった）
        # ★一覧カードでの同定は廃止★（2026-08-16・運営者判断）
        #   出典は大手サイトへ寄せると決めたので、メーカー公式の一覧で
        #   同定する経路ごと消した（該当していた3機種はDMMへ移した）。
        card = None
        if card is not None:
            out["release"] = card["release"]
            # ★カードの公式名を正として後段へ渡す★（2026-08-04・Codex93回目の指摘2）
            #   表記ゆれを許した以上、記事名・名鑑検索・公開データが
            #   こちらの持っていた表記のままだと「公式で確かめた名前」ではなくなる。
            out["identity_name"] = card["name"]
            out["identity_binding"] = "MAKER_LIST_CARD"
            out["identity_evidence"] = card["evidence"]
            _log(f"  公式の個別ページを取得できないため、同じ公式の一覧カードで"
                 f"同定しました: {card['name']} / {card['release']}")
            return out
        out["problems"].append(f"公式ページを取得できません: {e}")
        return out
    final_url = str(((_fin or {}).get("url") if isinstance(_fin, dict) else None)
                    or official_url)
    if final_url != official_url:
        # ★同一メーカー内でも「別のページ」への転送は通さない★
        #   （2026-08-02・Codex34回目。機種Aが同社の機種Bへ一時転送されると、
        #     slugと公式URLはAのまま、中身はBの記事を作れた）
        #   https化・www・末尾スラッシュの違いだけは許す（redirect_problemの判定）。
        _why_rd = _nw.redirect_problem(official_url, final_url)
        if _why_rd:
            out["problems"].append(f"公式ページが{_why_rd}")
            return out
        _log(f"  公式ページが転送されました（同一ページ扱い）: "
             f"{official_url[:60]} → {final_url[:60]}")
    # ★尾部にはそのメーカーの社名・銘柄だけを追加で許す★（2026-08-02・Codex27回目）
    #   検査を丸ごと外していたら「Lすーぱぁびん娘（SP）|BELLCO」のような
    #   派生機の公式URLを本機として通せた。社名の飾り（|BELLCO / |Sammy）は
    #   名簿から作った許可で通し、派生の印（SP等）は従来どおり弾く。
    # ★読める状態のページか先に見る★（2026-08-02・Codex37回目）
    #   待ち行列の再処理中にHTTP200のメンテ画面が出ると、
    #   「名前が一致しません」（永久理由）として正しい新台を打ち切れた。
    _why_bad = _nw.bad_page(html, looks_like_list=True)
    if _why_bad:
        out["problems"].append(f"公式ページが読める状態ではありません（{_why_bad}）")
        return out
    # ★題がエラー文の soft 404 も待つ★（2026-08-02・Codex39回目。
    #   classify と同じ判定。無いと「名前が一致しません」＝永久理由になった）
    _t_low = unicodedata.normalize("NFKC", _nw.page_title(html)).lower()
    if any(w.lower() in _t_low for w in _nw._BAD_PAGE_WORDS):
        out["problems"].append(
            f"公式ページが読める状態ではありません（題がエラー文です: "
            f"{_nw.page_title(html)[:40]!r}）")
        return out
    # ★回胴機の判定は「ページ全体」ではなく機種固有の領域で★
    #   （2026-08-02・Codex28〜29回目。共通ナビの「パチスロ」の一語で
    #     パチンコ機のページが通ってしまう）
    #   見るのは題とH1だけ。名前の規格印（L/S）も回胴機の証拠に数える。
    _text = _nw._visible_text(html)
    # ★h1は可視のものだけをHTML解析で読む★（2026-08-02・Codex55回目。
    #   正規表現の全h1読みだと、隠しh1の「パチスロ」が回胴機の証拠になった）
    _head_txt = _nw.page_title(html) + " " + " ".join(_nw._visible_h1s(html))
    _head_txt = unicodedata.normalize("NFKC", _head_txt)
    # ★企業の定型句は種目の証拠から除く★（2026-08-02・Codex50回目）
    #   「…|パチンコ・パチスロメーカー」の定型句がパチスロの証拠になり、
    #   ぱちんこページの拒否も打ち消していた。
    _head_txt = _head_txt.replace("パチンコ・パチスロメーカー", "")
    _slot_w = ("パチスロ", "スロット", "スマスロ", "回胴", "ぱちスロ")
    _slot_ev = (any(w in _head_txt for w in _slot_w)
                or _mc._gen_mark(name) in ("L", "S"))
    # ★パチンコ語は、パチスロ語と同居していても打ち消さない★
    #   （2026-08-02・Codex55回目。「パチンコ ○○」のh1に隠しh1の
    #     「パチスロ」を添えるだけで拒否が解除できた。定型句は上で
    #     除いてあるので、残ったパチンコ語は種目の印として信じる）
    _pachi_ev = any(w in _head_txt
                    for w in ("ぱちんこ", "パチンコ", "スマパチ"))
    if _pachi_ev or not _slot_ev:
        out["problems"].append(
            "パチスロのページに見えません（題・見出しに回胴機の証拠が無い）")
    ok, why = _mc.page_is_machine(
        html, name,
        extra_tail_ok=_mc.maker_brand_cores(maker) if maker else None,
        strict_all_tail=True)
    if not ok:
        # ★かぎ括弧の公式題は、抜き出した機種名の完全一致で照合する★
        #   （2026-08-02・Codex42回目。実在＝山佐「「スマスロパリピ孔明」公式サイト」
        #     ・大都「大都技研「スロット ワールドダイスター」製品サイトはこちら!」。
        #     題の語検査では通らず、大都の8月導入機を出せない経路だった）
        #   条件は厳しいまま＝①「…」から抜いた名前の芯が指定名と完全一致
        #   ②規格の印（L/S）が食い違わない。派生機（…SP等）は芯が違うので通らない。
        _mn = _nw.machine_name(html)
        _mn_core = _mc._ci.normalize_core(_mn)
        _nm_core = _mc._ci.normalize_core(name)
        _g1, _g2 = _mc._gen_mark(_mn), _mc._gen_mark(name)
        # ★かぎ括弧の外も検査する★（2026-08-02・Codex46回目）
        #   「「機種名」SP公式サイト」のように、括弧の外の派生印を見ないと
        #   別版の公式ページを通せた。外に許すのは社名・飾り・定型句
        #   （公式サイト・製品サイトはこちら等）だけ。
        _ttl = _nw.page_title(html)
        _pre = _ttl.split("「", 1)[0]
        _suf = _ttl.split("」", 1)[1] if "」" in _ttl else ""
        _extra46 = _mc.maker_brand_cores(maker) if maker else None
        _outside_ok = (_mc._after_ok(_pre, _nm_core, name, _extra46)
                       and _mc._after_ok(_suf, _nm_core, name, _extra46))
        if "「" in _ttl and _outside_ok and _mn_core and _mn_core == _nm_core \
                and not (_g1 and _g2 and _g1 != _g2):
            ok = True
            _log(f"  公式題はかぎ括弧形。抜き出した機種名の完全一致で照合: {_mn[:30]}")
    if not ok:
        out["problems"].append(
            f"公式ページと名前が一致しません（{why}）: "
            f"公式のタイトル={_nw.page_title(html)[:40]!r} / 指定名={name!r}")
    if maker:
        out["problems"] += _verify_maker(final_url, maker)
    else:
        out["problems"].append("メーカーが指定されていません")
    got = _nw.release_month(_text)
    if maker:
        lv = _release_from_official_list(maker, official_url)
        if not got and lv:
            # ★個別ページに年月が無ければ、公式一覧のカードから取り直す★
            #   （2026-08-02・Codex27回目。サミーは一覧に「2026.9」・個別には無し）
            got = {"value": lv, "precision": "month",
                   "quote": "メーカー公式一覧のカードに記載"}
        elif got and lv and lv != got["value"]:
            # ★個別と一覧の食い違いは公開しない★（2026-08-02・Codex47回目）
            #   更新の途中かもしれない＝待てば解ける。
            out["problems"].append(
                f"登場年月が公式の個別ページと一覧で食い違っています"
                f"（個別={got['value']} / 一覧={lv}）")
            return out
    if not got:
        # ★人間確認済みの控え（release_overrides）★（2026-08-02・Codex46回目）
        #   山佐は導入年月を画像でしか載せない＝機械では読めない実在形。
        #   運営者が公式の画像を目視確認して書いた値だけを最後の控えに使う。
        #   無人タスクはこのファイルに書かない（読むだけ）。
        ov = _release_override(official_url)
        if ov:
            got = {"value": ov["value"], "precision": "month",
                   "quote": f"運営者確認: {ov.get('source', '')[:60]}"}
            _log(f"  登場年月は運営者確認の控えを使用: {ov['value']}")
    if not got:
        out["problems"].append(
            "公式ページに登場年月が書かれていません（こちらで日付を補わない）")
        return out
    out["release"] = str(got.get("value") or "")
    if release and str(release) != out["release"]:
        if release_is_cache:
            # ★待ち行列の年月は「控え」＝公式が変えたら現在の公式値で続行★
            #   （2026-08-02・Codex31回目。以前は食い違いを永久理由として
            #     台帳送りにし、正しい新年月を取得済みなのに機種を失っていた）
            _log(f"  公式が登場年月を変えました（控え={release} → "
                 f"公式={out['release']}）。公式の値で続けます")
        else:
            # 手入力（--release）の食い違いは従来どおり止める
            out["problems"].append(
                f"登場年月が公式と違います（公式={out['release']} / "
                f"渡された値={release}）")
    if not _nw.is_recent(out["release"]):
        out["problems"].append(
            f"登場年月が新台の範囲外です（{out['release']}）")
    return out


RELEASE_OVERRIDES = r"（書類フォルダ）/uchidokoro/release_overrides.json"


def _release_override(url: str):
    """人間確認済みの登場年月（公式が画像でしか載せない機種用）。無ければNone。"""
    try:
        d = _sj.read_json(RELEASE_OVERRIDES, expect=dict)
    except Exception:                     # noqa: BLE001
        return None
    it = (d.get("items") or {}).get(url.rstrip("/") + "/")         or (d.get("items") or {}).get(url)
    if isinstance(it, dict) and re.match(r"^20\d\d-\d\d$", str(it.get("value") or "")):
        return it
    return None


# ★一覧の読み直しは一晩に1社1回★（描画つきの一覧もあるため）
_LIST_HINT_CACHE: dict = {}


def _release_from_official_list(maker: str, official_url: str) -> str:
    """★メーカー公式の一覧のカードに書かれた登場年月★（個別に無いときの控え）

    渡された値・待ち行列の記録は使わず、いま公式一覧を読み直して取る。
    取れなければ空文字（＝「書かれていません」として待つ・fail-closed）。
    """
    if maker not in _LIST_HINT_CACHE:
        hints = {}
        try:
            cats = _sj.read_json(_nw.CATALOGS, expect=dict)["catalogs"]
            conf = cats.get(maker)
            if conf and _nw.is_catalog(conf) \
                    and str(conf.get("status") or "") == "ACTIVE":
                # ★メーカー公式の一覧を読む経路は削除済み★（台帳#377）
                #   `list_url` はもう名簿に無いので、ここへは来ない。
                html = ""
                if html:
                    # ★健全な一覧と確かめてから控えを使う★（2026-08-02・Codex31回目）
                    #   見張りと同じ検査（印・最低件数・拒否画面）を通す。
                    _marker = conf.get("list_marker")
                    _tn = unicodedata.normalize("NFKC", _nw.page_title(html))
                    _pu = _nw.product_urls(html, conf["list_url"],
                                           conf["link_prefix"])
                    _least = int(conf.get("min_expected") or 1)
                    if (len(_pu) >= _least
                            and (not _marker or _tn.startswith(
                                unicodedata.normalize("NFKC", _marker)))
                            and not _nw.bad_page(html, looks_like_list=True)):
                        hints = _nw.list_release_hints(
                            html, conf["list_url"], conf["link_prefix"])
                    else:
                        _log(f"  一覧が健全に読めないので年月の控えを使いません（{maker}）")
        except Exception as e:            # noqa: BLE001
            _log(f"  一覧の年月の控えを読めませんでした（{maker}）: {e}")
        _LIST_HINT_CACHE[maker] = hints
    return str(_LIST_HINT_CACHE[maker].get(
        official_url.rstrip("/") + "/", "") or "")


def _verify_maker(official_url: str, maker: str) -> list:
    """★そのURLは本当にそのメーカーの場所か★（名簿の link_prefix で見る）"""
    try:
        cats = _sj.read_json(_nw.CATALOGS, expect=dict)["catalogs"]
    except Exception as e:                # noqa: BLE001
        return [f"メーカー名簿を読めません: {e}"]
    conf = cats.get(maker)
    if not conf or not _nw.is_catalog(conf):
        return [f"メーカーが名簿にありません（{maker!r}）"]
    # ★見張っていない社は通さない★（2026-07-31・Codex19回目）
    #   名簿に名前だけあって場所（link_prefix）が空の社が実際に5つある。
    #   空だと照合が働かず、**どんなURLでもその社の公式として通っていた**。
    if str(conf.get("status") or "") != "ACTIVE":
        return [f"メーカー {maker} はまだ見張れていません"
                f"（状態={conf.get('status')}）"]
    pre = str(conf.get("link_prefix") or "")
    if not pre:
        return [f"メーカー {maker} の公式の場所が名簿にありません"
                "（照合できないので通しません）"]
    # ★www・httpsの違いは同じ場所として扱う★（2026-08-02・Codex35回目）
    #   redirect_problem はwww差を許すのに、ここが生の前方一致だったので、
    #   名簿がwww付き・転送先がwww無しの正しい新台を永久拒否できた。
    import urllib.parse as _up

    def _hp(u: str):
        q = _up.urlparse(u)
        return (q.netloc.lower().removeprefix("www."), q.path)

    ph, pp = _hp(pre)
    oh, op = _hp(official_url)
    if oh != ph or not op.startswith(pp):
        return [f"公式URLが {maker} の場所ではありません"
                f"（名簿は {pre[:48]}… / 渡されたURLは {official_url[:48]}…）"]
    return []


def _verify_release(html: str, release: str) -> list:
    """★公式ページに書いてある登場年月と同じか★（試験と再利用のために残す）

    ここで見るのは「メーカー自身が自社の機種について書いた年月」なので、
    独立2出典は求めない（自社の発表が一次情報）。
    ただし**こちらが入力した値をそのまま信じることはしない**。
    """
    got = _nw.release_month(_nw._visible_text(html))
    if not got:
        return ["公式ページに登場年月が書かれていません"
                "（こちらで日付を補わない）"]
    if str(got.get("value")) != str(release):
        return [f"登場年月が公式と違います（公式={got.get('value')} / "
                f"渡された値={release}）"]
    return []


# ★試験用の目印★（本番の待ち行列を汚さないため・2026-07-31に実際に混入した）
TEST_MARKS = ("zzz_", "確認機", "テスト機", "m.example", "x.example")


def _remember_url(name, url, maker, release, reason) -> bool:
    """★URLを待ち行列へ入れる（名前が無くてもよい）★

    覚えられなかったときに黙るのが一番危ない。
    seen には入るので、覚え損ねた機種は二度と出てこない。
    """
    if any(w in f"{name} {url}" for w in TEST_MARKS):
        return True
    try:
        pend = _pend.load()
        # ★機種IDも渡す★（2026-08-16・台帳#376）
        #   URLは変わりうるが機種IDは機種ごとに1つ。同じ機種を
        #   二重に持たないための鍵になる。
        _pend.add(pend, name, url, maker, release, reason,
                  source_machine_id=_dmm_machine_id(url),
                  identity_source="dmm" if _dmm_machine_id(url) else "")
        _pend.save(pend)
        return True
    except Exception as e:                # noqa: BLE001
        _log(f"  ★待ち行列に入れられませんでした: {url} / {e}★")
        # ★台帳にも残せなければ「見た」ことにしない★（2026-07-31・Codex20回目）
        #   どちらにも残らないまま seen に入れると、その機種は二度と出てこない。
        return _record_issue("site", "structural", "MATERIAL", "PENDING_WRITE_FAILED",
                       "新台を待ち行列に入れられませんでした",
                       f"{url} / {e}")


def _remember(name, official_url, maker, release, problems) -> None:
    """★あとで載る見込みがあるなら覚えておく★（翌日やり直すため）"""
    if not retry_later(problems):
        return
    _remember_url(name, official_url, maker, release,
                  " / ".join(problems)[:300])


# ★ロックを失ったまま書かない★（2026-08-11・台帳#269）
#   生存信号を打てなくなった＝他のタスクに奪われた可能性がある。
#   書く直前（1日1機種の枠を使う所）で止める（fail-closed）。
_LOCK_LOST: list = []


def _claim_today(official_url: str, scheduled: bool = False) -> bool:
    """★1日1機種の上限をコードに守らせる★（人の判断に任せない）"""
    # ★★書く直前に、実際にロックを持っているか自分で確かめる★★
    #   （2026-08-11・依頼152の指摘②）
    #   印（_LOCK_LOST）を見るだけでは足りない。プロセスが長く止まって
    #   ロックを奪われた後にメインが先に動き出すと、見張りの糸が
    #   気づく前に枠を取れてしまう。ここで同期して確かめる。
    if _LOCK_LOST:
        print("★ロックの生存信号を打てなくなりました → 何も書きません★: "
              + str(_LOCK_LOST[0])[:120])
        return False
    ctx = os.environ.get("UCHIDOKORO_LOCK_CTX")
    if ctx:
        c = _run_capped(
            [sys.executable, os.path.join(BASE, "scripts", "task_lock.py"),
             "check", "--ctx", ctx], capture_output=True, text=True,
            encoding="utf-8", errors="replace")
        if c.returncode != 0:
            print("★いまロックを持っていません → 何も書きません★: "
                  + (c.stderr or c.stdout or "").strip()[:150])
            _LOCK_LOST.append("check が非0")
            return False
    slug = _ba.slug_from_url(official_url)
    g = _run_capped(
        [sys.executable, os.path.join(BASE, "scripts", "task_guard.py"),
         # ★無人で動いていることを申告する★（2026-08-30）
         #   ここはロックを持っている前提の経路なので二重になるが、
         #   ★ロックを取り忘れた実行が「手動」に見えて関所が緩む★のを防ぐ。
         # ★★外側の申告をそのまま渡す★★（Codexの指摘）＝
         #   常に付けていたので、★手で動かした実行まで無人扱い★になり、
         #   その日は対話セッションが仕事を出せなくなる（今日直した欠陥の再発）。
         # ★★手動なら手動だと言う★★（2026-08-30・Codexの指摘1）
         #   ★黙っているとロックで推測され、無人に見える★＝
         #   この経路はロックの取得が必須なので、手で動かしても無人扱いになり、
         #   ★その日は対話セッションが仕事を出せなくなる★。
         "claim", "--task", "add-machine", "--slug", slug,
         "--scheduled" if scheduled else "--manual"],
        cwd=BASE, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if g.returncode != 0:
        print((g.stdout or g.stderr or "").strip()[:200])
        return False
    return True


PUSH_PENDING = os.path.join(BASE, ".push-pending.json")


def _head() -> str:
    r = _run_capped(["git", "rev-parse", "HEAD"], cwd=BASE,
                       capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return (r.stdout or "").strip()


# ★★外部プロセスには必ず打ち切り時間を付ける★★
#   （2026-08-25・Codexの26回目）
#   ★1か所ずつ書くと必ず漏れる★ので、入口を1つにして既定値を持たせる。
#   ローカルの処理でも、子プロセスやファイルシステムが固まれば
#   **上限なく待ち続ける**＝タスクが黙って止まり、ロックが延び、
#   翌朝の更新タスクまで巻き添えになる。
#   ★呼ぶ側が timeout を明示したときは、そちらを優先する★。
PROC_TIMEOUT = 300


def _run_capped(args, **kw):
    """打ち切り時間つきで外部プロセスを動かす（既定 PROC_TIMEOUT 秒）。"""
    kw.setdefault("timeout", PROC_TIMEOUT)
    return subprocess.run(args, **kw)   # ★ここだけ素の呼び出し★


def _dirty_before_from_mark():
    """★公開の目印から「始める前に変わっていた一覧」を取る★

    ★取れないときは None を返す★＝関所が「分からない」と答えて止まる。
    ここで空配列を返すと「綺麗だった」と嘘をつくことになる。
    """
    try:
        m = _sj.read_json(_pub.IN_PROGRESS, expect=dict,
                          allow_missing=True, default=None)
    except Exception:                                        # noqa: BLE001
        return None
    if not isinstance(m, dict):
        return None
    v = m.get("dirty_before")
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return sorted(set(v))
    return None


def _dirty_before_kept(slug: str):
    """★いま控えてある「始める前の状態」を持ち越す★

    ★同じ機種のものだけ★（別の公開の控えを引き継がない）。
    読めない・形が違う・機種が違うなら None（＝関所が止める）。
    """
    try:
        m = _sj.read_json(PUSH_PENDING, expect=dict,
                          allow_missing=True, default=None)
    except Exception:                                        # noqa: BLE001
        return None
    if not isinstance(m, dict) or str(m.get("slug") or "") != slug:
        return None
    v = m.get("dirty_before")
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return v
    return None


def _mark_push_pending(slug: str, sha: str = "", stage: str = "COMMITTED",
                       parent: str = "") -> None:
    """★どのコミットを出そうとしているかまで残す★（Codex20回目）

    slug だけだと、やり直すときに「コミットからやり直す」ことになり、
    変更が無いので必ず失敗していた。

    ★必ず原子的に書く★（2026-08-01・Codex23回目）
      直接 "w" で開くと先に中身が消える。書いている途中で止まると
      壊れた目印が残り、翌日から**全部の公開が「目印が壊れています」で
      恒久停止**していた（人が直すまで出せない）。
      完成させてから置き換えれば、いつ止まっても目印は前か後の完全な形。
    """
    # ★★「始める前に何が変わっていたか」をここへ引き継ぐ★★
    #   （2026-08-25・Codexの26回目。★私の直しは本番では効いていなかった★）
    #   ★公開の目印（.publish-in-progress.json）は、関所を呼ぶ**前**に
    #     mark_done() が消す★ので、関所は dirty_before を見られなかった。
    #   ＝便乗の遮断が、通常の経路では一度も働いていなかった。
    #   push をやり直す経路もこの目印しか読まないので、ここに載せる。
    # ★★一度控えた値を、あとから消さない★★（2026-08-25・本番で踏んだ）
    #   ★書く場所が3か所ある★＝
    #     ①公開のあと（on_written）… 公開の目印がまだ生きているので取れる
    #     ②③push の途中 … ★このときは目印がもう消えている★
    #   ②③で取り直すと None になり、**関所が「読めない形」で止める**。
    #   ＝せっかく引き継いだ値を、自分で上書きして壊していた。
    #   → 目印から取れなければ、いま控えてある値をそのまま持ち越す。
    _db = _dirty_before_from_mark()
    if _db is None:
        _db = _dirty_before_kept(slug)
    _pub.write_atomic(PUSH_PENDING, json.dumps(
        {"slug": slug, "sha": sha, "stage": stage,
         "parent": parent, "at": _now(), "dirty_before": _db},
        ensure_ascii=False))


def _clear_push_pending() -> None:
    try:
        os.remove(PUSH_PENDING)
    except FileNotFoundError:
        pass


def _committed_on_top(parent: str, slug: str) -> bool:
    """★あの続きが、もうコミットされているか★

    先端の親が控えた先端と同じで、その説明に機種名が入っていれば、
    「コミットは通ったが目印を上げる前に止まった」と判断できる。
    """
    r = _run_capped(["git", "log", "-1", "--format=%P%x1f%B"], cwd=BASE,
                       capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return False
    got = (r.stdout or "").split(chr(31))
    if len(got) < 2:
        return False
    parents = got[0].split()
    return len(parents) == 1 and parents[0] == parent and slug in got[1]


# ★出す作業の時間制限★（2026-08-11・依頼155の①）
#   ロックの期限は30分。始まってしまった git commit / git push は
#   途中でロックを失っても止まらないので、期限より十分短く切る。
LOCK_SAFE_TIMEOUT = 600


def lock_still_mine(where: str) -> list:
    """★書く・出す直前に、いまもロックを持っているか確かめる★

    （2026-08-11・依頼153の②）以前は1日1機種の枠を取るときに1回見るだけで、
    そのあとの公開・コミット・pushは確かめていなかった。
    30分以上止まってロックが別の実行へ移ったあと復帰すると、
    **旧い実行がそのまま出し続けられる**。
    """
    if _LOCK_LOST:
        return [f"{where}: ロックを失っています（{str(_LOCK_LOST[0])[:100]}）"]
    ctx = os.environ.get("UCHIDOKORO_LOCK_CTX")
    if not ctx:
        return []                              # 手動実行（ロック無し）は対象外
    # ★★確認だけでなく、その場で延長する★★（2026-08-11・依頼155の①）
    #   check は「持ち主が自分か」を見るだけで**期限を延ばさない**。
    #   そのため「期限切れ寸前に確認が通り、直後に別の実行が奪う」窓が残る。
    #   heartbeat は所有者の確認と延長を一度に行うので、通った時点から
    #   30分の猶予が付き、この窓が閉じる。
    # ★★例外で落ちない★★（2026-08-29・Codexのレビュー16・中①）
    #   ここで投げると、理由の配列を返さずタスク全体が traceback で終わり、
    #   ★その晩の新台公開が0件になる★（黙って止まる型）。
    #   ★止める側に倒す★＝分からないときは持っていないものとして扱う。
    try:
        c = _run_capped(
            [sys.executable, os.path.join(BASE, "scripts", "task_lock.py"),
             "heartbeat", "--ctx", ctx], capture_output=True, text=True,
            encoding="utf-8", errors="replace")
    except Exception as e:                # noqa: BLE001
        _LOCK_LOST.append(f"{where} で heartbeat を呼べません")
        return [f"{where}: ロックを確かめられません（{str(e)[:60]}）"]
    if c.returncode != 0:
        _LOCK_LOST.append(f"{where} で heartbeat が非0")
        return [f"{where}: いまロックを持っていません"]
    return []


def _already_published(sha: str) -> tuple:
    """★記録したコミットが、もう出してあるか★（2026-08-29・台帳#495）

    ★返すもの★＝(出してある?, 出してあると言えない理由)

    ★★「いま読者に出ている先端」の求め方は1か所★★
      （2026-08-29・Codexのレビュー17）
      公開先の確定・URLの検証・リモートへの問い合わせ・形の検査は
      `prepush_gate.remote_main_tip()` が正本。
      ★ここが聞くのは「GitHubのmainへ出したか」まででよい★＝
      この目印は「コミットしたが出せていない」を表すものなので、
      片付けてよいかは**出せたかどうか**で決まる（配信の完了ではない）。
      ★同じ規則を2か所に書くと、片方だけ緩めても
        もう片方が拾って試験は緑になる★（罠③）。

    ★ここで足すのは2つだけ★
      ①HEAD がその先端と同じか（古いところから次を作らせない。
        ★「出していないコミットが0」では足りない★＝HEAD が古くても0件になる）
      ②記録した sha が、その先端の祖先か
    """
    if not sha:
        return False, "記録に sha がありません"
    try:
        tip, why = _pg.remote_main_tip(timeout=NET_TIMEOUT)
    except Exception as e:                # noqa: BLE001
        return False, f"公開先の先端を調べられません（{str(e)[:60]}）"
    if not tip:
        return False, why
    try:
        head = _head()
    except Exception as e:                # noqa: BLE001
        # ★例外にせず理由を返す★（Codexのレビュー16・中①）
        #   ここで投げると、理由の配列を返さずタスク全体が落ち、
        #   ★その晩の新台公開が0件になる★（黙って止まる型）。
        return False, f"手元の先端を調べられません（{str(e)[:60]}）"
    if not head or head != tip:
        return False, (f"手元の先端（{str(head)[:12]}）が公開先の先端"
                       f"（{tip[:12]}）と違います")
    try:
        anc = _run_capped(["git", "merge-base", "--is-ancestor", sha, tip],
                          cwd=BASE, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
        rc = anc.returncode
    except Exception as e:                # noqa: BLE001
        return False, f"祖先かどうかを確かめられません（{str(e)[:60]}）"
    if rc == 1:
        return False, f"記録した {sha[:12]} はまだ出ていません"
    if rc != 0:
        # ★確かめられなかっただけのものを「出ていない」と断定しない★
        #   （Codexのレビュー16・軽微②）止めるのは同じだが、
        #   ★台帳や報告に嘘の理由が残る★のを防ぐ。
        return False, (f"記録した {sha[:12]} が出ているか確かめられません"
                       f"（終了値 {rc}）")
    return True, ""


def retry_push_first() -> list:
    """★前回コミットしたのに出せていないものを、先に出す★

    これを片付けないまま次の機種へ進むと、
    未pushのコミットが「許していないファイル」として後続を全部止める。
    """
    if not os.path.isfile(PUSH_PENDING):
        return []
    try:
        got = _sj.read_json(PUSH_PENDING, expect=dict)
    except Exception as e:                # noqa: BLE001
        return [f"出せていない公開の目印が壊れています: {e}"]
    slug = got.get("slug") or ""
    sha = got.get("sha") or ""
    stage = got.get("stage") or ("COMMITTED" if sha else "WRITTEN")
    if stage == "WRITTEN":
        # ★もうコミットされていないか先に見る★（2026-07-31・Codex22回目）
        #   git commit が通った直後に止まると、目印は WRITTEN のままなのに
        #   変更はコミット済みで、コミットからやり直すと必ず失敗していた。
        parent = got.get("parent") or ""
        if parent and _committed_on_top(parent, slug):
            _log(f"★{slug} はもうコミットされていました★ pushだけやります")
            ng = push_after_publish(slug, already_committed=True)
            if ng:
                return [f"{slug} をまだ出せません: " + " / ".join(ng)[:300]]
            _log(f"出せました: {slug}")
            return []
        # ★書いたがコミットまで行けなかった★ 続きからやる
        _log(f"★書いたのにコミットまで行けていません: {slug}★ 続きをやります")
        ng = push_after_publish(slug)
        if ng:
            return [f"{slug} をまだ出せません: " + " / ".join(ng)[:300]]
        _log(f"出せました: {slug}")
        return []
    now = _head()
    if sha and now != sha:
        # ★★あのときのコミットが先端でない★★
        #   ★実際に起きたこと★（2026-08-29・台帳#495）
        #     出し忘れの目印が1つ残っていたせいで、
        #     ★夜の新台タスクが毎晩なにも公開せずに終わっていた★。
        #     エラーも出ないので誰にも届かない（黙って0件が続く型）。
        #     しかも実際には、そのコミットはもう出してあった。
        #     （あとから別の作業のpushが通り、目印だけ消し忘れていた）
        #   ★機械で確かめられたときだけ、目印を消して先へ進む★
        #     確かめられなければ、いままでどおり人が確かめる（fail-closed）。
        ok_pub, why_pub = _already_published(sha)
        if ok_pub:
            # ★★消す直前に、いまもロックを持っているか確かめる★★
            #   （Codexのレビュー15・重大②）ロックは★貸出★なので、
            #   30分止まっている間に別の実行へ移り、その実行が
            #   ★新しい目印を書いている★ことがある。
            #   確かめずに消すと、★別の実行が出す予定のものを消す★。
            ng = lock_still_mine("出してある目印を消す直前")
            if ng:
                return ng
            # ★★読んだときと同じ目印かを、もう一度読んで確かめる★★
            try:
                again = _sj.read_json(PUSH_PENDING, expect=dict)
            except Exception as e:        # noqa: BLE001
                return [f"出せていない公開の目印を読み直せませんでした: {e}"]
            if (again.get("slug") != got.get("slug")
                    or again.get("sha") != got.get("sha")
                    or (again.get("stage") or "") != (got.get("stage") or "")):
                return ["出せていない公開の目印が、確かめている間に"
                        "書き換わりました（消していません）"]
            _log(f"★{slug} はもう出してありました★（記録={sha[:12]}）"
                 " 目印を消して続けます")
            try:
                os.remove(PUSH_PENDING)
            except OSError as e:
                return [f"出せていない公開の目印を消せませんでした: {e}"]
            return []
        return [f"出せていない公開（{slug}）のあとに別のコミットがあります"
                f"（記録={sha[:12]} / いま={now[:12]}）。人が確かめてください"
                f"／{why_pub}"]
    _log(f"★前回コミットしたのに出せていないものがあります: {slug}★ 先に出します")
    # ★コミットはやり直さない★（変更が無いので必ず失敗していた・Codex20回目）
    ng = push_after_publish(slug, already_committed=True)
    if ng:
        return [f"{slug} をまだ出せません: " + " / ".join(ng)[:300]]
    _log(f"出せました: {slug}")
    return []


def finish_publish(res: dict, pend: dict = None) -> list:
    """★公開したあとの後始末★（2026-07-31・Codex17回目）

    push が通って初めて「終わった」。
    通らなかったものを待ち行列から外すと、翌日やり直せなくなる。

    ★行列は呼び出し元のものを使う★（2026-08-01・give_up_now と同じ穴の予防）
      ここで読み直して外すと、呼び出し元が持つ古い行列に残ったままになり、
      あとから保存された瞬間に外したはずの機種が蘇る。
    """
    ng = lock_still_mine("公開の仕上げ（コミット・push）")
    if ng:
        return ng                      # ★出さない★
    # ★目印は公開部が「途中」を消す前に作ってある★（Codex22回目）
    #   ここで作ると、公開部から戻る間に止まったときに目印が無くなる。
    ng = push_after_publish(res["slug"])
    if ng:
        return ng
    qid = res.get("pending_id")
    if qid:
        if pend is None:
            pend = _pend.load()
        if _pend.done(pend, qid):
            _pend.save(pend)
            _log(f"待ち行列から外しました: {res.get('name')}")
    return []


# ★件数の上限は置かない★（2026-08-07・運営者決定）
#   新台は導入日が決まっていて待てない。待ち行列にあるものは全部やる。
#   ★代わりに時刻で区切る★
#     このタスクは23:30に始まり、5:05に更新タスクが動く。件数無制限のまま
#     朝までかかると、更新タスクがロック待ちで当日動けなくなる（60分待って
#     SKIPPED_LOCKED）。そこで**この時刻を過ぎたら新しい機種に着手しない**。
#     いま処理中の機種は最後まで通す（途中で放り出さない）。
#     書き換え系のタスクにも同じ仕組みがある（task-budget の deadline_hhmm）。
NEW_MACHINE_DEADLINE_HHMM = "04:30"


# ★無人実行が新しい機種に着手してよい時間帯★（2026-08-11・台帳#293）
#   このタスクは23:30に始まり、04:30で新規着手を止める。
NEW_MACHINE_START_HHMM = "23:00"


def past_deadline(now=None, scheduled: bool = False) -> bool:
    """新しい機種に着手してよい時刻を過ぎたか。

    ★手動か無人かを区別する★（2026-08-11・台帳#293）
      以前は時刻だけを見て「04:30〜08:00 なら止める」としていた。
      そのため**08:00より後に遅れて起動した無人実行**は、締切を過ぎているのに
      件数の上限も無いまま処理を続けられた（上限を撤廃したのは
      「時刻で区切るから」という前提だったので、前提が崩れていた）。
      無人実行は**決まった時間帯（23:00〜04:30）の外なら常に止める**。
      手動（対話セッション）は昼間に流すので締切を効かせない。
    """
    import datetime as _dt
    t = (now or _dt.datetime.now()).strftime("%H:%M")
    if not scheduled:
        return False                      # 手動は締切なし（人が見ている）
    return not (NEW_MACHINE_START_HHMM <= t or t < NEW_MACHINE_DEADLINE_HHMM)


def pick_work(pend: dict) -> list:
    """★今日やる機種を、古い順に並べて返す★（2026-07-31・Codex18回目）

    以前は最古の1件しか返していなかった。
    その1件が記事にできない状態だと、**翌日も同じ1件が選ばれ**、
    後ろに記事にできる新台があっても最大60日待たされていた。
    ＝早く見つけた機種ほど遅れる、という目的と正反対の動きだった。

    順に試して、**実際に公開できた1件**で止める。
    """
    # ★最後に試した日が古い順★（2026-07-31・Codex21回目）
    #   見つけた日だけで並べると、先頭の数件が詰まっているとき
    #   **6件目以降は一度も試されないまま60日で打ち切られていた**。
    #   最後に試した日で回せば、全部が順ぐりに当たる。
    items = _pend.due(pend)
    return sorted(items, key=lambda x: (x.get("last_try") or "",
                                        x.get("first_seen") or "",
                                        x.get("queue_id") or ""))


def pending_questions(pend: dict) -> list:
    """★待ち行列の「同じ機種かもしれない2行」「ページが消えた行」を、2AIへの問いとしてログに出す★（2026-11-15）

    ★機械は候補を挙げるだけ★（作るのは pending_machines.same_machine_questions）。
    答えは pending_same.py が書く（手順書の「2AIの輪を閉じる」で必ず答える）。出した問いを返す。
    """
    qs = _pend.same_machine_questions(pend)
    for q in qs:
        _log(f"  ★2AIに聞くこと（待ち行列）: {q['text']}")
    return qs


def give_up_now(pend: dict, queue_id: str, url: str, name: str,
                problems: list) -> None:
    """★何度やっても無理なものは、行列から出して台帳へ★

    行列に残すと、そのぶん後ろが詰まる。
    黙って消すのではなく、要確認台帳に残して人が見られるようにする。

    ★呼び出し元が持っている行列（pend）から外す★（2026-08-01・複数夜の通しで見つけた）
      以前はここでファイルを読み直して外していたので、
      ループが手元に持つ古い行列には残ったままだった。
      次の機種の「試した」を保存した瞬間に**古い行列ごと上書きされ、
      台帳へ移したはずの機種が毎晩蘇っていた**（台帳にも毎晩同じ件が積まれる）。
      行列の保存は「1回の実行につき1つの行列オブジェクト」に一本化する。
    """
    if not _record_issue("site", "structural", "MATERIAL", "PENDING_PERMANENT_BLOCK",
                   "新台を記事にできません（やり直しても変わらない理由）",
                   f"{name} / {url} / " + " / ".join(problems)[:1200]):
        # ★台帳に残せなかったら行列からも外さない★（消えるより残るほうがまし）
        _log(f"  ログに残せなかったので待ち行列に残します: {name or url}")
        return
    try:
        if _pend.done(pend, queue_id):
            _pend.save(pend)
            _log(f"待ち行列から出しました（理由はこのログの上）: {name or url}")
    except Exception as e:                # noqa: BLE001
        _log(f"  ✗ 待ち行列から出せませんでした: {e}")


def _expect_maker(work: dict) -> str:
    """★最初に確かめたメーカーの表示名★（出典に合わせて選ぶ）

    （2026-08-16・依頼213の指摘5）
    控えには出典ごとに別の欄で覚えている（`dmm_maker` / `pworld_maker`）。
    どちらか片方だけを見ると、
      ・DMMの控えにP-WORLD時代の表示名をぶつけて**合っているのに止まる**
      ・DMM内で表示名が変わっても**気づけない**
    のどちらかが起きる。
    """
    if str(work.get("identity_source") or "") == "dmm":
        return str(work.get("dmm_maker") or "")
    return str(work.get("pworld_maker") or "")


def _maker_conflicts(work: dict) -> list:
    """★覚えている表示名と食い違った値★（出典に合わせて選ぶ）"""
    key = ("dmm_maker" if str(work.get("identity_source") or "") == "dmm"
           else "pworld_maker")
    return list(work.get(key + "_conflict") or [])


def _dmm_machine_id(url: str) -> str:
    """DMMの機種ページのURLなら、その機種IDを返す（違えば空）。"""
    import re as _re
    m = _re.match(r"^https?://p-town\.dmm\.com/machines/(\d{1,7})/?$",
                  str(url or "").strip())
    return m.group(1) if m else ""


CALENDAR_FRESH_DAYS = 2


def calendar_day(work: dict, today: str = "") -> str:
    """★2日以内にDMMの導入カレンダーで見た日付★（無ければ空）

    待ち行列は、カレンダーで見た日付を calendar_day、見た日を calendar_seen に持つ（dmm_discover が書く・pending_machines.note_calendar）。
    ★古い日付は使わない★＝カレンダーから消えた・延びた機種の日付で記事を作らない（番兵の🔴と同じ線）。
    """
    import datetime as _dtc
    import re as _rec
    # ★カレンダー専用の欄だけを見る★（Codexの指摘＝release_seen は機種ページから取った日付でも更新される）
    day = str(work.get("calendar_day") or "")
    if not _rec.fullmatch(r"20\d\d-\d\d-\d\d", day):
        day = ""
    seen = str(work.get("calendar_seen") or "")
    if not day or not _rec.fullmatch(r"20\d\d-\d\d-\d\d", seen):
        return ""
    # ★新しさは番兵と同じ1か所で決める★（代役 review448＝月が替わると夜だけ先月の確かめた日付を捨て、待ち行列から外した）
    if not _pend.calendar_fresh(day, seen, today or _pend._today(), CALENDAR_FRESH_DAYS):
        return ""
    return day


CALENDAR_LOOK_MONTHS = 4


def calendar_lookup(machine_id: str, near: str, fetch_month=None) -> str:
    """★DMMの導入カレンダーで、その機種の導入日を探し直す★（2026-11-11・運営者の判断「2A」）

    公開済みの機種を育てるとき、機種ページがまだ「未定」なら、公開したときの日付（near）の月から
    CALENDAR_LOOK_MONTHS か月ぶんのカレンダーを読み、同じ機種IDの日付を返す（延期にも追いつく）。
    ★見つからない・読めない月がある・同じIDが2つの日に出る★なら空（＝今までどおり本人性で止まって2AIへ）。
    """
    import re as _rec
    if not _rec.fullmatch(r"\d{1,7}", str(machine_id or "")) \
            or not _rec.fullmatch(r"20\d\d-\d\d(-\d\d)?", str(near or "")):
        return ""
    if fetch_month is None:
        import dmm_calendar as _dc
        fetch_month = _dc.fetch
    y, m = int(near[:4]), int(near[5:7])
    hits = set()
    for _ in range(CALENDAR_LOOK_MONTHS):
        try:
            rows = fetch_month(y, m)
        except Exception as e:            # noqa: BLE001
            _log(f"  DMMの導入カレンダー {y}年{m}月を読めません（日付を使いません）: {str(e)[:90]}")
            return ""
        hits |= {str(r.get("release_date") or "") for r in rows or []
                 if str(r.get("id") or "") == str(machine_id)}
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    hits.discard("")
    if len(hits) != 1:
        if len(hits) > 1:
            _log(f"  DMMの導入カレンダーに同じ機種が2つの日で出ています（使いません）: {sorted(hits)}")
        return ""
    return hits.pop()


def _ask_page_day(work: dict, mid: str, got: dict, today: str = "", unread: bool = False, runs=None) -> bool:
    """★★機種ページの日付で導入3日前を過ぎ、一度は試して記事にできていない機種は、その日付が今も正しいかを2AIへ問う★★
    （2026-12-21・運営者「11時以降に直して」＝ドラゴンズドグマ2の機種ページが延期前の 12/21 に戻り、毎朝🔴が出た）。

    ★全部の新台には聞かない★（毎晩何機種もある）＝一度は記事づくりを試した（runs が1以上）機種だけ
    （★tries は見ない★＝待ち行列に入った時点で1になり、見つけ直しでも増える・Codex review434 の5）。
    ★2AIの判断がすでにある日付には聞かない★（CONFIRM＝その日付で🔴が正しい／UNDECIDED は parse が「未定」として返すのでここへ来ない）。
    ★答えが来るまで待つ★（Codex review434 の2・review435 の4＝聞いたまま古い日付で記事を作りうる。一晩だけの印だと、
    翌晩に機種ページを取れないと答えの無いまま進めた）＝聞いた日付を asked_page_day に残し、2AIの判断が付くか、
    機種ページで別の日付を確かめるまで、夜の処理が記事づくりを止める（_awaiting_page_day）。
    ★聞いた晩は「導入日を確かめた」としない★（release_checked を外す＝答えの前に60日の打ち切りに当たらない・review435 の5）。
    聞いたら True。
    """
    import release_verdict as _rv
    day = str((got or {}).get("release_date") or "")
    try:
        # ★runs を渡されたらそれを使う★（本人性確認は、今晩の mark_tried で増やす前の回数を渡す・Codex review438 の1）
        _runs = int((work or {}).get("runs") if runs is None else runs or 0)
    except (TypeError, ValueError):
        _runs = 0
    if len(day) != 10 or _runs < 1:
        return False
    if not _rv.page_day_near(day, today) or _rv.verdict(mid, day, today=today) != "":
        return False
    _log(f"  ★2AIに聞くこと（待ち行列）: "
         f"{_rv.question_text(str(work.get('name') or ''), mid, day, page_day=True, page_unread=unread)}")
    work["asked_page_day"] = day
    work.pop("release_checked", None)
    return True


def _awaiting_page_day(work: dict, today: str = "") -> bool:
    """★機種ページの日付が正しいかを2AIに聞いて、まだ答えが無いか★（Codex review435 の4）

    答え（CONFIRM・UNDECIDED）が付いたら印を外して False。★答えが無ければ、機種ページを取れない晩も True★。
    """
    import release_verdict as _rv
    day = str((work or {}).get("asked_page_day") or "")
    if not day:
        return False
    mid = _dmm_machine_id(work.get("identity_url", ""))
    if not mid or _rv.verdict(mid, day, today=today) != "":
        work.pop("asked_page_day", None)
        return False
    return True


def _page_day_held(work: dict, today: str = "") -> bool:
    """★残っている機種ページの日付を、2AIが延期・未定と記録しているか★（Codex review436 の3）

    機種ページを取れなかった晩や、毎晩の発見が release_tbd を外した晩でも、その日付で記事づくりへ進まないため。
    ★ただし2AIが正しいと決めた別のカレンダーの日付（2日以内に見た）があれば止めない★（その日付で記事にする）。
    """
    import release_verdict as _rv
    pr = str((work or {}).get("page_release") or "")
    mid = _dmm_machine_id((work or {}).get("identity_url", ""))
    cal = calendar_day(work, today) if today else calendar_day(work)
    # ★機種ページが年月までで、カレンダーの日付を2AIが延期・未定と記録していれば同じに止める★（代役 review445）
    if len(pr) == 7 and mid and cal:
        return _rv.month_verdict(mid, cal, pr, today=today) == "UNDECIDED"
    if len(pr) != 10 or not mid or not _rv.page_day_undecided(mid, pr, today=today):
        return False
    return not (cal and cal != pr and _rv.calendar_ok(mid, cal, today=today))


def _page_day_confirmed(work: dict, today: str = "") -> bool:
    """★残っている機種ページの日付そのものを、2AIが正しいと決めているか★（ログを分けるため・Codex review439 の4）"""
    import release_verdict as _rv
    pr = str((work or {}).get("page_release") or "")
    mid = _dmm_machine_id((work or {}).get("identity_url", ""))
    return bool(len(pr) == 10 and mid and _rv.verdict(mid, pr, today=today) == "CONFIRM")


def _page_day_released(work: dict, today: str = "") -> bool:
    """★残っている機種ページの日付は2AIが延期と記録済みで、別のカレンダーの日付（2日以内に見た）を2AIが正しいと決めているか★
    （Codex review437 の2）。★機種ページそのものが「未定」と書いている行は対象外★（page_undecided＝そちらは parse が決める）
    """
    import release_verdict as _rv
    pr = str((work or {}).get("page_release") or "")
    mid = _dmm_machine_id((work or {}).get("identity_url", ""))
    if (work or {}).get("page_undecided") or len(pr) != 10 or not mid:
        return False
    # ★残っている機種ページの日付そのものを、2AIが正しいと決め直した★（Codex review438 の2）
    if _page_day_confirmed(work, today):
        return True
    if not _rv.page_day_undecided(mid, pr, today=today):
        return False
    cal = calendar_day(work, today) if today else calendar_day(work)
    return bool(cal and cal != pr and _rv.calendar_ok(mid, cal, today=today))


def _absorb_undecided(work: dict, mid: str, page_day: str, cal: str) -> None:
    """★★機種ページを読んで、導入日が「未定」か、2AIが延期と記録した日付（page_day）だと分かったときの待ち行列の書き方★★

    見直し（_fill_missing_dmm）と本人性確認（run_one）の両方から呼ぶ（Codex review441 の2＝別々に書くと片方だけ問いが抜けた）。
    ★呼ぶ前に機種名の照合を通すこと★。cal＝2日以内にカレンダーで見た日付（calendar_day）。
    """
    import release_verdict as _rv
    work["release_tbd"] = True
    work.pop("release_day", None)         # ★未定になったら古い日は使わない★
    work.pop("asked_page_day", None)      # ★2AIの答えが付いた・聞いた日付はもう出ていない（Codex review436 の4）★
    if page_day:
        # ★★機種ページには日付があり、2AIがその日付を延期・未定と記録している★★（2026-12-21・Codex review434 の3）＝
        #   今晩は記事づくりへ進まないが、「未定」の印は付けず、機種ページの日付も消さない
        #   （番兵がその日付で2AIの判断を照会する＝取れない晩も、判断が CONFIRM に変わっても正しく知らせる）
        _pend.note_page_release(work, False)
        _pend.note_page_date(work, page_day)
        _log((f"  機種ページは {page_day} まで（日付なし）で、DMMの導入カレンダーの {cal} は2AIが延期・未定と記録しています"
              "（今晩は進めません）: " if len(page_day) == 7 else
              f"  機種ページの導入日 {page_day} は、2AIが延期・未定と記録しています（その日付は使いません）: ")
             + f"{work.get('identity_url', '')}")
        # ★カレンダーに別の新しい日付があり、2AIの判断がまだ無ければ聞く★（Codex review435 の1）。
        #   CONFIRM なら parse がその日付で読むのでここへ来ない
        #   ★「効いている判断」で見る★（代役 review447＝機種ページが年月だったときの CONFIRM は calendar_ok が断るのに、
        #   ここが素の verdict を見て聞き直さず、止まったままになった）
        if cal and cal != page_day and _rv.month_verdict(mid, cal, "") == "":
            _log(f"  ★2AIに聞くこと（待ち行列）: "
                 f"{_rv.question_text(str(work.get('name') or ''), mid, cal, page_said=page_day)}")
        return
    _pend.note_page_release(work, True)   # ★番兵が見る印（機種ページそのものが「未定」）★
    _log(f"  導入日はまだ未定です（DMM）: {work.get('identity_url', '')}")
    # ★★カレンダーには日付があるのに機種ページが「未定」＝食い違い。どちらが正しいかは2AIが決める★★（2026-12-20・運営者の判断「A」）
    #   2AIが「未定」と決めた（UNDECIDED）なら聞き直さない（カレンダーの日付が変わるか、7日たつと聞き直す）
    if cal:
        if _rv.verdict(mid, cal) == "UNDECIDED":
            _log(f"  DMMの導入カレンダーは {cal} ですが、2AIが「未定」と決めています（その日付は使いません）")
        else:
            _log(f"  ★2AIに聞くこと（待ち行列）: {_rv.question_text(str(work.get('name') or ''), mid, cal)}")


def _absorb_page_read(work: dict, mid: str, got: dict, runs=None) -> str:
    """★★機種ページで導入日を読めたときの待ち行列の書き方★★（★呼ぶ前に機種名の照合を通すこと★）

    見直し（_fill_missing_dmm）と本人性確認（run_one）の両方から呼ぶ（Codex review441 の1・3＝別々に書くと、
    本人性確認で「未定」・年月だけ・新台の範囲外の日付に変わった晩に古い日付が残った）。
    got＝release_date・release_from_calendar・page_day_overruled。runs＝_ask_page_day へ渡す回数。
    返すもの＝"page"（機種ページの日付を2AIに聞いた・答えを待つ）／"calendar"（機種ページが年月までで、カレンダーの日付を
    2AIに聞いた）／""（聞いていない）。
    """
    # ★機種ページが日付を書いていた時だけ「未定」の印を外す★（2AIが正しいと決めたカレンダーの日付で読めた時は残す＝番兵が導入日を過ぎて🔴を出し続けない）
    #   ★名前の照合を通ってから★（別の機種のページの日付・印で、正しい記録を書き換えない・Codex review425）
    # ★2AIが延期と記録した機種ページの日付の代わりにカレンダーの日付で読んだときは、「未定」の印を付けず、
    #   機種ページの日付を残す★（Codex review435 の2＝印を付けると機種ページの日付が消え、番兵が判断を照会できない）
    _overruled = str(got.get("page_day_overruled") or "")
    _pend.note_page_release(work, bool(got.get("release_from_calendar")) and not _overruled)
    if _overruled:
        _pend.note_page_date(work, _overruled)
    elif not got.get("release_from_calendar"):
        _pend.note_page_date(work, got.get("release_date") or "")   # ★機種ページで確かめた日付を残す（Codex review423）★
    # ★機種ページが聞いたのと別の日付になった（「未定」・延期と記録済みでカレンダーの日付で読んだ時も）なら、聞いた印を外す★
    #   （同じ日付のままなら答えを待ち続ける・Codex review435 の4）
    if work.get("asked_page_day") and (got.get("release_from_calendar")
                                       or work.get("asked_page_day") != got.get("release_date")):
        work.pop("asked_page_day", None)
    _asked = ""
    if not got.get("release_from_calendar"):
        _asked = "page" if _ask_page_day(work, mid, got, runs=runs) else ""
    # ★★機種ページが年月までで、カレンダーに日付（2日以内に見た）があり、導入が近いのに2AIの判断が無ければ問う★★
    #   （Codex review442 の2＝番兵はその日付を2AIが正しいと決めるまで🔴にしないので、問いが無いと誰も決めない）
    _rd = str(got.get("release_date") or "")
    if len(_rd) == 7 and not got.get("release_from_calendar"):
        import release_verdict as _rv_m
        _cal_m = calendar_day(work)
        # ★2AIの判断を待っている間（導入3日前より先も）は、60日の打ち切りに当てない★（代役 review446＝打ち切りが
        #   記事づくりより先に走り、保留する前に外れた）
        if _cal_m and _rv_m.month_verdict(mid, _cal_m, _rd) == "":
            work.pop("release_checked", None)
        # ★判断は month_verdict で見る★（別の月の日付への CONFIRM は、判断したときの年月が今と同じときだけ効く・代役 review445）
        # ★別の月の日付は、導入3日前より先でもすぐ聞く★（代役 review447＝遠いあいだ機種ページの月で記事を作った。
        #   機種ページとカレンダーの食い違いなので2AIが決める・運営者の判断「A」）
        if _cal_m and (_rv_m.page_day_near(_cal_m) or not _cal_m.startswith(_rd)) \
                and _rv_m.month_verdict(mid, _cal_m, _rd) == "":
            _log(f"  ★2AIに聞くこと（待ち行列）: "
                 f"{_rv_m.question_text(str(work.get('name') or ''), mid, _cal_m, page_month=_rd)}")
            _asked = _asked or "calendar"
            # ★答えの前に60日の打ち切りに当てない★（Codex review444 の2）＝上で外している（判断が無ければ必ず外す）
    if got.get("release_date"):
        work["release"] = got["release_date"][:7]   # 待ち行列は年月まで
        # ★日まで分かったら別の欄に残す★（2026-10-02）
        #   年月のままだと番兵が「その月の1日」で見るので、
        #   10/19導入の機種を10/1導入と読んで誤って知らせていた（ウミンチュ）。
        if len(got["release_date"]) >= 10:
            work["release_day"] = got["release_date"][:10]
        else:
            # ★日から月へ戻ったら、古い日を捨てる★（Codex review200）
            work.pop("release_day", None)
    return _asked


def _fill_missing_dmm(work: dict) -> dict:
    """★DMMの機種ページから名前と導入日を読み直す★（2026-08-16・台帳#376）

    ★見出しから機種名を作らない★（DMMの見出しはSEOの飾りつき）。
    ここは**待ち行列が覚えている名前が、まだそのページの機種を指しているか**
    を確かめるだけにする。指していなければ使い回しの疑いとして止める。
    ★取れるのは導入日（と、あれば型式名・メーカー）★
    """
    import dmm_machine as _dm
    mid = _dmm_machine_id(work.get("identity_url", ""))
    if not mid:
        return work
    # ★★機種ページが「未定」でも、2日以内にカレンダーで見た日付があればそれを使う★★（2026-11-11・運営者の判断「2A」）
    #   ★★ただし2AIが「その日付で正しい」と決めたときだけ★★（2026-12-20・運営者の判断「A」＝カレンダーはその1つだけでは足りない。
    #   受け取るかは dmm_machine.use_calendar_day が release_verdict を見て決める）
    _cal = calendar_day(work)
    # ★候補が空でも呼ぶ★（前に受け取った日付をここで消す・Codex review421）
    if _dm.use_calendar_day(mid, _cal):
        _log(f"  DMMの導入カレンダーの日付を控えます（機種ページが未定のときに使う・2AIが正しいと確かめ済み）: {_cal}")
    try:
        got = _dm.fetch(mid)
    except _dm.ReleaseUndecided as _e_u:
        # ★DMMが導入日を「未定」と書いている★（2026-10-02）
        #   読めないのではなく決まっていない。印を残し、番兵は知らせない。
        _pend.clear_page_gone(work)       # ★ページは在る★
        # ★★名前が合わないページの「未定」では何も書き換えない★★（Codex review425・426＝別の機種のページで
        #   release_tbd を付け release_day を消し、正しい導入日の🔴が消えた）。名前の食い違いとして止める
        _nm_u = str(work.get("name") or "")
        if _nm_u:
            _ok_u, _why_u = _dm.name_matches(str(getattr(_e_u, "heading", "") or ""), _nm_u)
            if not _ok_u:
                work["_name_conflict"] = str(getattr(_e_u, "heading", "") or "")[:60]
                _log(f"  ★待ち行列の名前が機種ページと合いません: {_why_u[:110]}★")
                return work
        _absorb_undecided(work, mid, str(getattr(_e_u, "page_day", "") or "")
                          if isinstance(_e_u, _dm.PageDayUndecided) else "", _cal)
        return work
    except _dm.MachineError as e:
        _log(f"  機種ページを見直せませんでした: {str(e)[:110]}")
        # ★★機種ページで日付を一度も確かめていないなら、カレンダーの日付で正しいかを2AIへ問う★★（Codex review425＝
        #   番兵はカレンダーだけの日付では🔴にしないので、2AIが決めないと導入日を過ぎても誰も知らせない）
        if _cal and not work.get("page_release"):
            import release_verdict as _rv_e
            if _rv_e.month_verdict(mid, _cal, "") == "":
                _log(f"  ★2AIに聞くこと（待ち行列）: {_rv_e.question_text(str(work.get('name') or ''), mid, _cal, page_unread=True)}")
        # ★★前に残した機種ページの日付を2AIが延期と記録していて、カレンダーに別の日付があれば、取れない晩もその日付を問う★★
        #   （Codex review436 の1＝延期と記録した日付を page_release に残すようにしたので、上の条件を通れなくなった）
        _pr_e = str(work.get("page_release") or "")
        # ★★前に機種ページで見た日付が近く、まだ2AIに聞いていなければ、取れない晩も聞いて答えを待つ★★（Codex review437 の1＝
        #   取れた晩しか聞かなかったので、初めて聞くべき晩に取れないと、判断を通さず記事づくりへ進んだ）
        if len(_pr_e) == 10 and not work.get("asked_page_day"):
            _ask_page_day(work, mid, {"release_date": _pr_e}, unread=True)
        # ★★前に見た機種ページが年月までなら、取れない晩もカレンダーの近い日付を問う★★（Codex review443 の1）
        if len(_pr_e) == 7 and _cal:
            import release_verdict as _rv_e3
            if (_rv_e3.page_day_near(_cal) or not _cal.startswith(_pr_e)) and _rv_e3.month_verdict(mid, _cal, _pr_e) == "":
                _log(f"  ★2AIに聞くこと（待ち行列）: "
                     f"{_rv_e3.question_text(str(work.get('name') or ''), mid, _cal, page_unread=True, page_month=_pr_e)}")
        if _cal and len(_pr_e) == 10 and _cal != _pr_e:
            import release_verdict as _rv_e2
            if _rv_e2.page_day_undecided(mid, _pr_e) and _rv_e2.month_verdict(mid, _cal, "") == "":
                _log(f"  ★2AIに聞くこと（待ち行列）: "
                     f"{_rv_e2.question_text(str(work.get('name') or ''), mid, _cal, page_said=_pr_e, page_unread=True)}")
        # ★★ページが無い（404）晩を数える★★（2026-11-14）＝DMMが機種IDを振り直した古い行を見つけるため。
        #   ★外す・まとめるは2AI★（2026-11-15・pending_questions → pending_same.py）
        if (getattr(e, "observations", None) or {}).get("http_status") == 404:
            _pend.note_page_gone(work)
            _log(f"  機種ページがありません（404・{work['page_gone']['nights']}晩目）")
        return work
    _pend.clear_page_gone(work)           # ★ページは在る★
    # ★取れた＝導入日は未定ではない★＝名前の照合より先に印を外す
    #   （2026-10-02・Codex review201。後ろで外すと、名前が食い違った機種が
    #     古い未定の印のまま毎晩黙って待ち続けた）
    work.pop("release_tbd", None)
    work["release_checked"] = _pend._today()
    # ★名前が今もこのページの機種を指しているか★
    name = str(work.get("name") or "")
    if name:
        ok, why = _dm.name_matches(got["heading"], name)
        if not ok:
            # ★ここで名前を書き換えない★（見出しは飾りつきで機種名ではない）
            #   指していないなら、使い回しか別機種。翌晩やり直すのではなく
            #   止めて人・2AIに見てもらう（黙って別機種の記事を作らないため）。
            work["_name_conflict"] = got["heading"][:60]
            _log(f"  ★待ち行列の名前が機種ページと合いません: {why[:110]}★")
            return work
    _absorb_page_read(work, mid, got)
    if got.get("maker") and not work.get("dmm_maker"):
        work["dmm_maker"] = got["maker"]
    # ★★名簿に足された社を、待ち行列にも効かせる★★（2026-08-17）
    #   ★穴だったところ★＝控えに入った時点で名簿に無かった社は
    #   `maker` が空のまま固定され、**あとで名簿へ足しても直らなかった**。
    #   毎晩「名前かメーカーが取れない」で飛ばされ、その機種は永久に公開
    #   できない（実例: LBトリプルクラウンX-300／清龍ジャパン。
    #   名簿には同じ日に足してあったのに、待ち行列が古いままだった）。
    #   ★新しい照合の規則は作らない★＝見つけたときと同じ索引を通す。
    if not work.get("maker") and got.get("maker"):
        try:
            import dmm_discover as _dd2
            _mid = (_dd2.maker_index().get(_dd2._norm(got["maker"]))
                    or _dd2.dmm_maker_key(got["maker"]))
        except Exception as e:            # noqa: BLE001
            _mid = ""
            _log(f"  メーカー名簿を読めません（結び直しません）: {e}")
        if _mid:
            work["maker"] = _mid
            _log(f"  メーカーを結びました: "
                 f"{got['maker']} → {_mid}")
    if got.get("model_code") and not work.get("dmm_model_code"):
        work["dmm_model_code"] = got["model_code"]
    return work



def fill_missing(work: dict) -> dict:
    """★毎回、公式ページを見直して名前と年月を最新にする★

    ★空を埋めるだけにしない★（2026-08-02・Codex38回目）
      一時的なエラー画面の題（「ページが見つかりません」等）が名前として
      待ち行列に固定されると、復旧後も `or` のせいで直らず、
      「公式ページと名前が一致しません」（永久理由）で機種を失っていた。
      **読めた時は必ず公式の現在値で置き換える**（読めなければ従来値のまま）。
      こちらで作らないのは従来どおり（公式に無ければ空のまま）。
    """
    # ★P-WORLDはP-WORLDの読み方で★（2026-08-13・夜間タスクが検出）
    #   メーカー公式用の読み方は「ページの題＝機種名」とみなす。
    #   P-WORLDの題には宣伝用の語が並ぶので、名前が変わったように見え、
    #   **使い回しの疑いで全件が落ちた**（2026-08-12の夜に実際に発生）。
    # ★DMMの機種ページ以外は、通信する前に断る★（依頼217の指摘2）
    _ng = identity_url_problem(work.get("identity_url", ""))
    if _ng:
        _log(f"  同定に使えないURLなので見直しません: {_ng[:110]}")
        return work
    # ★同定の正はDMM★（2026-08-16・台帳#376）。P-WORLDへは通信できない。
    if _dmm_machine_id(work.get("identity_url", "")):
        return _fill_missing_dmm(work)
    try:
        c = _nw.classify(work["identity_url"], None)
    except Exception as e:                # noqa: BLE001
        _log(f"  公式ページを見直せませんでした: {e}")
        return work
    if c.get("official_name"):
        if work["name"] and work["name"] != c["official_name"]:
            # ★芯まで変わっていたら「直す」ではなく使い回しの疑い★
            #   （2026-08-02・Codex41回目。無条件の置き換えだと、
            #     URLが別機種に使い回されたとき新しい名前へ追随して
            #     別機種として公開し、元の機種が黙って消える）
            _old_core = _mc._ci.normalize_core(work["name"])
            _new_core = _mc._ci.normalize_core(c["official_name"])
            # ★規格の印（L/S）が入れ替わったら、芯が同じでも別機種★
            #   （2026-08-02・Codex42回目。芯はL/Sを落とすので、
            #     L北斗の拳→S北斗の拳の使い回しに追随して公開できた）
            _og = _mc._gen_mark(work["name"])
            _ng = _mc._gen_mark(c["official_name"])
            if _og and _ng and _og != _ng:
                work["_name_conflict"] = c["official_name"]
                _log(f"  ★規格の印が変わっています（使い回しの疑い）: "
                     f"{work['name'][:30]} → {c['official_name'][:30]}★")
                return work
            if _old_core and _new_core and _old_core != _new_core:
                work["_name_conflict"] = c["official_name"]
                _log(f"  ★機種名の芯が変わっています（使い回しの疑い）: "
                     f"{work['name'][:30]} → {c['official_name'][:30]}★")
                return work
            _log(f"  名前を公式の現在値に直します: "
                 f"{work['name'][:30]} → {c['official_name'][:30]}")
        work["name"] = c["official_name"]
    rel = (c.get("release") or {}).get("value") or ""
    if rel:
        work["release"] = rel
    return work


# ★通信の打ち切り時間★（2026-08-25・Codexの25回目）
#   ★通信に時間制限が無いと、固まったときに例外も戻り値も出ず、
#     終了の記録すら残らない★＝ロックが延びて朝の更新タスクまで止まる。
NET_TIMEOUT = 120


def push_after_publish(slug: str, already_committed: bool = False) -> list:
    """★公開したら関所を通してpushする★（2026-07-31・Codex16回目）

    手元に置いたままにすると、翌日の実行が「許していない変更がある」で止まる。
    **確かめる → コミット対象を選ぶ → コミット → もう一度確かめる → push**
    の順で、1つでも引っかかったら出さない。

    ★★出す手前でロックを確かめる★★（2026-08-11・依頼154の②）
      以前は「枠を取るとき」と「公開の仕上げ」でしか見ていなかったので、
      **未完了公開の再開経路（retry_push_first）が素通り**していた。
      さらに、確かめた直後に長く止まると、所有権が移ったあとに
      コミットやpushができた。入口・commit直前・push直前の3か所で見る。
    """
    ng = lock_still_mine("公開のpush（入口）")
    if ng:
        return ng
    gate = os.path.join(BASE, "scripts", "prepush_gate.py")

    def _run(*args):
        # ★PYTHONIOENCODING が必須★（2026-08-01・実際にpushまで通して見つけた）
        #   これが無いと、関所が「✗」を含む理由を印字しようとした瞬間に
        #   文字コードの失敗で落ち、**止まった本当の理由が化けて失われていた**。
        #   （同じ対策がこのファイルの他の subprocess には入っていた）
        return _run_capped([sys.executable, gate, "--slug", slug, *args],
                              cwd=BASE, capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})

    # ★最初から --commit を呼ぶ★（2026-07-31・Codex18回目）
    #   引数なしの関所は「作業ツリーとコミットが一致しているか」まで見る。
    #   公開した直後は必ず一致していないので、**新台は1件もpushできなかった**。
    #   （公開の下見だけして、通しで動かしていなかったので気づけなかった）
    #   --commit の中でも、目印・許した範囲・サイト監査は同じように通る。
    # ★すでにコミット済みなら、コミットからやり直さない★（Codex20回目）
    #   出せなかったものをやり直すとき、変更はもう無い。
    #   それでもコミットしようとして「nothing to commit」で落ち、
    #   **push へ一度もたどり着けなかった**。
    if not already_committed:
        # ★コミットする前の先端を残す★（2026-07-31・Codex22回目）
        #   git commit が通った直後に止まると、目印は WRITTEN のままなのに
        #   変更はもうコミット済みで、次はコミットからやり直して
        #   「nothing to commit」で永久に止まっていた。
        _mark_push_pending(slug, "", "WRITTEN", parent=_head())
        r = _run("--commit")
        if r.returncode != 0:
            return ["関所で止まりました（コミット対象の選別）: "
                    + _hide((r.stdout or r.stderr or "").strip())[:300]]
        # ★コミットする前に「これから出す」と残す★（2026-07-31・Codex19回目）
        #   コミットしたあと push で落ちると、手元にだけ機種がある状態になる。
        #   翌日は machines.json にあるので「既に登録」と判定され、
        #   待ち行列から永久に外れ、さらに未pushコミットが後続のpushも塞ぐ。
        # ★コミット文にも本当の区分を書く★（2026-08-05。
        #   「先行記事・status: preview」は新台経路では**もう使っていない**表現で、
        #   実際の成果物（判定書つき・statusなし）と食い違っていた）
        msg = (f"feat(machines): 新台 {slug} を追加（{_machine_class(slug)}）\n\n"
               "出典2件で一致した項目だけを載せています（DMM単独確認の値は記事に明記）。"
               "検索に載せるかは判定書（PageDecision v1）が決めます。\n\n"
               "Co-Authored-By: Claude <自動タスク> <noreply@anthropic.com>\n")
        ng = lock_still_mine("コミットの直前")
        if ng:
            return ng
        c = subprocess.run(["git", "commit", "-m", msg], cwd=BASE,
                           timeout=LOCK_SAFE_TIMEOUT,
                           capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if c.returncode != 0:
            return ["コミットできませんでした: "
                    + _hide((c.stdout or c.stderr or "").strip())[:300]]
        _mark_push_pending(slug, _head())
    # ★関所に入る前に「検査対象のコミット」を固定する★（2026-08-02・Codex35回目）
    #   関所の後で _head() を取り直すと、その隙間に増えた
    #   未検査のコミットを「検査済み」としてpushできた（34回目の直し漏れ）。
    checked_sha = _head()
    # ★コミットしたあと、もう一度関所★（確かめた中身がそのまま出るか）
    r = _run()
    if r.returncode != 0:
        return ["関所で止まりました（コミット後の確認・pushしていません）: "
                + _hide((r.stdout or r.stderr or "").strip())[:300]]
    # ★確かめた先へ、確かめた枝だけを出す★（2026-07-31・Codex17回目）
    #   裸の `git push` は remote.<名>.push の refspec や push.default に
    #   左右されるので、**確かめた場所と違う所へ出せた**。
    sc = _pg.push_scope()
    # ★差分の基準（手元の origin/main）が、実際のリモートの先端と同じか★
    #   （2026-08-02・Codex24回目）手元の基準が実リモートより進んでいると、
    #   関所は「基準〜HEAD」しか見ないのに、pushは**確かめていない範囲ごと**出せる。
    #   食い違っていたら fetch して止める（次の実行が新しい基準で確かめ直す）。
    # ★★時間制限を必ず付ける★★（2026-08-25・Codexの25回目）
    #   `git push` には前から付いているのに、ここだけ無かった。
    #   認証補助が固まると**理由も残さずに止まり続ける**。
    try:
        lr = subprocess.run(
            ["git", "ls-remote", sc["remote"], f"refs/heads/{sc['dest']}"],
            cwd=BASE, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=NET_TIMEOUT)
    except subprocess.TimeoutExpired:
        return [f"push先の先端を確かめられませんでした"
                f"（{NET_TIMEOUT}秒で打ち切り・pushしていません）"]
    remote_sha = (lr.stdout or "").split()[0] if (lr.stdout or "").split() else ""
    base_sha = _run_capped(
        ["git", "rev-parse", sc["base"]], cwd=BASE, capture_output=True,
        text=True, encoding="utf-8", errors="replace").stdout.strip()
    if lr.returncode != 0 or not remote_sha:
        return ["push先の先端を確かめられませんでした（pushしていません）: "
                + _hide((lr.stderr or "").strip())[:200]]
    if remote_sha != base_sha:
        # ★★取り直せたかどうかを、そのまま伝える★★
        #   （2026-08-25・Codexの26回目）
        #   ★直す前は例外を捨てて、必ず「fetchした」と返していた★ので、
        #   時間切れでも認証失敗でも**取り直せたことになっていた**。
        #   ＝翌日「新しい基準で確かめ直す」前提が崩れ、同じ所で止まり続ける。
        _fetched, _why_f = True, ""
        try:
            _fr = subprocess.run(["git", "fetch", sc["remote"]], cwd=BASE,
                                 capture_output=True, text=True,
                                 encoding="utf-8", errors="replace",
                                 timeout=NET_TIMEOUT)
            if _fr.returncode != 0:
                _fetched = False
                _why_f = _hide((_fr.stderr or "").strip())[:160]
        except subprocess.TimeoutExpired:
            _fetched, _why_f = False, f"{NET_TIMEOUT}秒で打ち切り"
        _tail = ("fetchしたので、次の実行で確かめ直します（pushしていません）"
                 if _fetched
                 else f"★fetchできませんでした（{_why_f}）★"
                      "／次の実行も同じ所で止まります（pushしていません）")
        return [f"push先の先端（{remote_sha[:12]}）が手元の基準"
                f"（{base_sha[:12]}）と違います。" + _tail]
    # ★基準が今のHEADの祖先であることも確かめる★（早送り以外は出さない）
    anc = _run_capped(["git", "merge-base", "--is-ancestor", base_sha, "HEAD"],
                         cwd=BASE, capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    if anc.returncode != 0:
        return [f"手元の枝が基準（{base_sha[:12]}）の続きではありません"
                "（早送りで出せない形。人が確かめてください）"]
    # ★確かめた先端のまま、という条件つきでpushする★（2026-08-02・Codex25回目）
    #   ls-remote と push は別操作なので、その隙間に別PCがリモートを
    #   巻き戻すと、確かめていない範囲ごと再公開できた。
    #   「リモートが base_sha のままなら置き換える」を push 自体に持たせる。
    # ★pushするのは「関所を通したそのコミット」だけ★（2026-08-02・Codex34〜35回目）
    #   関所の間・後にコミットが増えていたら出さない。
    if _head() != checked_sha:
        return [f"関所の後にコミットが増えています（検査済み={checked_sha[:12]} / "
                f"いま={_head()[:12]}）。pushしていません（人が確かめてください）"]
    ng = lock_still_mine("pushの直前")
    if ng:
        return ng
    p = subprocess.run(
        ["git", "push",
         f"--force-with-lease=refs/heads/{sc['dest']}:{base_sha}",
         sc["remote"], f"{checked_sha}:refs/heads/{sc['dest']}"],
        cwd=BASE, timeout=LOCK_SAFE_TIMEOUT, capture_output=True, text=True,
        encoding="utf-8", errors="replace")
    if p.returncode == 0:
        _clear_push_pending()
    if p.returncode != 0:
        return ["pushできませんでした: "
                + _hide((p.stdout or p.stderr or "").strip())[:300]]
    _log(f"pushしました: {slug}")
    return []


# ★記事を作れるだけの材料があるか★（2026-08-12・依頼160のP1-6で関数にした）
#   ここは run_one の中に埋まっていて、試験は**本文に文字列があるか**しか
#   見られなかった。項目を1つ増やしても試験は通り、実際に数えているかは
#   確かめられない。★数える場所を関数にして、試験は実際に呼ぶ★
# ★ゲームの流れも「記事の中身」に数える★（2026-08-13・台帳#344）
#   2AIが2出典一致で決めた流れを材料に足すところまで通っていたのに、
#   ここで数えていなかったので「採用できた材料がありません」で止まっていた
#   （実際にモグモグ風林火山で発生）。導入前は流れが先に出るので、
#   数えないと**いちばん鮮度が価値になる時期に記事が作れない**。
MODULE_FIELDS = ("ceilings", "at_specs", "czs", "resets", "gameplays")


def empty_material() -> dict:
    """★材料は常にこの形で持つ★（2026-09-15・台帳#669）

    ★手で形を書かない★＝本物の比較器に空の一覧を渡して作る。
    書き写すと、比較器が項目を増やした日に静かにずれる。
    ★MODULE_FIELDS の残り（resets / gameplays）も同じ形で持つ★
    （2026-09-15・Codexの指摘）＝「常に同じ形」と言いながら
    2つ足りず、下流が `.get()` で拾っているだけの状態だった。
    """
    mat = _sl.compare([])
    for _key, _mod in (("ceilings", _cl), ("at_specs", _at), ("czs", _cz)):
        mat[_key] = _mod.compare([])
    for _key in MODULE_FIELDS:
        # ★形は比較器に合わせる★（2026-09-15・Codexの指摘）＝
        #   ★推測で辞書を書いていた★が、比較器はリストを返し、
        #   確定値の合流側も rows.append(row) とリストとして扱う。
        #   辞書のままだと、リセット・ゲーム性の確定値がある機種で
        #   落ちて、★その値が合流しない★。
        mat.setdefault(_key, {"adopted": [], "need_third": []})
    return mat


def normalize_material(mat) -> dict:
    """★呼ぶ側がどう作っても、ここから先は同じ形★（2026-09-15・Codexの指摘）

    ★`or empty_material()` では直らない★＝`{"adopted": {}}` のような
    **部分的な辞書は truthy** なので、そのまま先へ進み、
    あとで `mat["need_third"]` などで落ちる。
    ★足りない項目だけ埋める★（在るものは1つも書き換えない）。
    """
    base = empty_material()
    if isinstance(mat, dict):
        base.update(mat)
        for _key in MODULE_FIELDS:
            if not isinstance(base.get(_key), dict):
                base[_key] = {"adopted": [], "need_third": []}
            # ★中まで直す★（2026-09-15・Codexの指摘P2）＝
            #   浅く見るだけだと `{"resets": {"adopted": {}}}` が素通りし、
            #   合流の `rows.append(row)` でその項目だけ落ちる。
            for _inner in ("adopted", "need_third"):
                if not isinstance(base[_key].get(_inner), list):
                    base[_key][_inner] = []
    return base


def usable_material(mat: dict) -> dict:
    """材料のうち、記事の中身になるものだけを返す。

    ★型式名だけでは「材料あり」と数えない★（2026-08-02・Codex29回目）
      型式名は identity の正本として adopted に入るが、
      それしか無い記事（スペックも天井も無い）を作ってはいけない。
    ★天井・AT・CZ・リセットの採用分も数える★（Codex57回目／依頼160のP1-6）
      基本スペック直下しか見ておらず、天井などが2媒体一致していても
      「材料なし」で記事を永久に作れなかった。

    ★★読者に出る項目だけを数える★★（2026-08-29・台帳#497／自分で再現した）
      ★直す前は「型式名」1つだけを名簿で除いていた★ので、
      同じく読者に出ない「型」（machine_profile）が数に入っていた。
      ＝他に何も採れていない機種で型だけを確定させると、
        機種名と登場時期だけ・7つの箱すべて「未確認です」という
        ★読者に届く事実がゼロのページ★が公開されていた。
      ★名簿に足すだけにしない★＝次に読者非表示の項目が増えたら同じことが起きる。
      「読者に出る項目か」の正本は `confirmed_values.topic_of` なので、そこを見る。
      ★まとめて除外してはいけない★＝`ceiling_state = NONE` は
      「この機種に天井はありません」という**読者向けの事実**。
      一括で外すと、天井なし機種が永久に作れなくなる。
    """
    out = {k: v for k, v in (mat.get("adopted") or {}).items()
           if _cv.topic_of(k)}
    for key in MODULE_FIELDS:
        for i, c in enumerate((mat.get(key) or {}).get("adopted") or []):
            out[f"{key}#{i}"] = c
    return out


def _ask_key(question: str) -> str:
    """★質問の見分け★（2026-08-12・依頼164）

    同じ機種でも別の質問なら別の案件にする。
    質問の文そのものは長いので、確定値の項目名を鍵にする。
    見つからなければ質問の先頭を短く切って使う。
    """
    m = re.search(r"--field\s+([A-Za-z_][A-Za-z0-9_]*)", question or "")
    if m:
        return m.group(1)
    head = re.sub(r"[^\wぁ-んァ-ヶ一-龠ー]+", "", str(question or ""))[:16]
    return head or "unknown"


def question_record_body(question: str, code: str = "ASK_2AI") -> str:
    """★2AIへの問いの本文★＝**記録先の案内は問いの種類ごとに書き分ける**

    ★なぜ関数に切り出したか★＝ここが違う置き場へ案内すると、
    答える側は質問文どおりに動けない（2026-09-18・Codexの指摘で実際に起きた）。
    処理の中に埋めたままだと試験できないので、純関数にして直接確かめる。
    """
    # ★聞き方も記録先も違うので、案件ごとに書き分ける★（依頼192のP2）
    #   共通文に「confirmed_values へ記録」と書いていたため、
    #   メーカー表記の質問まで**違う置き場へ誘導**していた。
    if code == "ASK_2AI_MAKER":
        howto = ("手順は新台SKILL.mdの STEP 3-B-M（メーカー表記の照合）。"
                 "見るのは記事の原文ではなく、名鑑のその機種のページと"
                 "当事会社の公式サイトです。決まれば "
                 "maker_identity_cache.py --record へ控えます。\n")
    elif code == "ASK_2AI_LINEAGE":
        # ★★同じ出どころか、の問いは記録先が違う★★（2026-09-18・Codexの指摘）
        #   ★直す前はメーカー表記の質問に相乗りしていた★ので、
        #   台帳の本文が `maker_identity_cache` へ誘導していた＝
        #   質問文（「登録簿に系列を書いてください」）と正面から食い違っていた。
        howto = ("2つの名鑑の本文が似すぎています。同じ出どころ（転載）なら、"
                 "出典の登録簿 assets/data/source-registry.json に系列として"
                 "書いてください。以後は自動で1票にまとまります。\n"
                 "★『別々に取材しただけ』という答えは採りません★＝"
                 "実測では、独立した名鑑どうしの一致率は0%です。\n")
    else:
        howto = ("（手元の出典→3つ目の出典→検索で別系統）。"
                 "決まれば confirmed_values へ記録します。\n")
    return (f"{question}\n\n"
            "★機械では決められない意味の判断です★\n"
            "★人が判断する案件ではありません★＝新台タスクが同じ晩のうちに、"
            "材料を変えながらやり直します。\n"
            + howto
            + "1つの食い違いにつき3回まで（毎回材料を足す）。3回で2AIが割れたときだけ、"
              "両者の言い分と根拠URLを並べて運営者に判断してもらいます"
              "（owner_questions.py add）。それ以外は人へ回しません。")


def _record_question(slug: str, name: str, question: str, key: str = "",
                code: str = "ASK_2AI") -> bool:
    """★2AIで決まらなかったことを台帳へ★（2026-08-12・運営者決定）

    「人が直す項目をなくす」ので、機械が決められないことは 2AI へ回す。
    それでも答えが出ないまま公開まで来たときだけ、ここで知らせる。
    ★メールを送るのは台帳のまとめ（翌朝）★＝公開処理はメールで止めない。
    """
    return _record_issue(
        slug, "quality", "QUALITY", code,
        # ★質問ごとに別の案件にする★（2026-08-12・依頼164のP1）
        #   機種名だけだと、同じ機種の**別の質問**が同じ案件に合流し、
        #   片方の回数が満了しただけで新しい質問まで自動の輪から消える。
        f"{name}: 2AIで決まらなかった項目があります（{(key or _ask_key(question))}）",
        question_record_body(question, code))



def field_label(k: str) -> str:
    """項目の表示名。★知らない項目でも止まらない・黙って消さない★

    （2026-08-24・Codexの4回目の指摘＝2AIだけが答える項目が
      `spec_lookup.FIELDS` に無く、**KeyError で新台追加が止まっていた**）
    ★2AIが「早見表に使う天井はどれか」に正しく答えた機種ほど
      公開できない★という状態だった（実際に再現した）。

    ★関数として外に出してある★＝試験が**本物を呼べる**ように。
    中に隠したままだと、試験が同じ式を書き写すことになり、
    ★写しを採点する試験★になってしまう（今日それを何度もやった）。
    """
    got = _sl.FIELDS.get(k)
    if got:
        return got["jp"]
    lab = _cv.AI_ONLY_LABELS.get(k)
    if lab:
        return lab
    return f"{k}（名前が未登録）"          # ★消さずに、分かる形で出す★


def review_questions(reviews) -> list:
    """★出典の引用の周りが変わったものを、2AIへの質問にする★

    （2026-09-08・台帳#585）
    ★関数にした理由★＝run_one の中に埋めていたら、
      配線の試験が「文字がソースにあるか」しか見られず、
      **中身を空に壊しても緑**だった（壊し方の検査が見つけた）。
    ★止めるのではなく聞く★＝引用も同定の根拠も今もページに在る。
      変わったのはその周りなので、まだ根拠として成り立つかは2AIが決める。
    """
    out = []
    for r in (reviews or []):
        out.append("出典のページが変わっています（引用の周りが変わった／記録した引用や"
                   "同定の根拠が見当たらない）。いまのページを読んで、"
                   "この値の根拠としてまだ成り立つか判断してください"
                   "（成り立つなら今のページの文で confirmed_values.py --record し直す・"
                   "成り立たなければ、下の行の末尾にある命令でその項目だけ取り消す"
                   f"＝--field を省くと機種の確定値が全部消える）: {r}")
    return out


def _ledger_questions(out: dict, name: str) -> None:
    """★2AIへの問いを台帳へ載せる★（2026-09-10・CodexのP0で道具にした）

    ★早期終了の側からも呼ぶ★＝直す前は公開まで進んだ機種にしか効かず、
    ★読めなくて止まった機種ほど台帳に届かなかった★。
    """
    for q in out.get("ask_2ai") or []:
        if not _record_question(out.get("slug"), name, q):
            # ★載せられなくても公開は止めない★が、黙って消さない
            out["problems"].append(f"2AIへの質問を台帳に載せられません: {q[:80]}")


def _deliver_read_questions(out: dict, got: dict | None = None) -> None:
    """★型のついた失敗を、2AIへ出す列へ必ず合流させる★（2026-09-10）

    ★出口を1か所にする★＝早期終了が何本あっても、ここを通れば届く。
    ★二重に足さない★（同じ問いが並ぶと読む側が疲れる）。
    """
    seen = {str(q) for q in (out.get("ask_2ai") or [])}
    for src in (got or {}, out):
        for q in (src.get("read_questions") or []):
            s = str(q)
            if s and s not in seen:
                out.setdefault("ask_2ai", []).append(s)
                seen.add(s)


def run_one(name, official_url, maker, release, apply_it=False,
            release_is_cache=False,
            before_write=None, expect_maker: str = "",
            pending_id: str = "", page_day_work=None, page_day_runs=None) -> dict:
    """1機種を最後まで進める。

    page_day_work＝夜の処理の待ち行列の行（本人性確認で読んだ機種ページの日付を2AIに聞くときに印を付ける）／
    page_day_runs＝今晩の mark_tried で増やす前の回数（Codex review438 の1）
    """
    out = {"name": name, "slug": None, "wrote": [], "problems": [], "blocked": []}
    _log(f"=== 機種の処理開始: {name} / {maker} / {release} / {official_url} "
         f"/ 書き込み={'する' if apply_it else 'しない'} ===")
    # ★①まず公式ページと名前が同じ機種を指しているか★
    vo = verify_official(name, official_url, maker, release,
                         release_is_cache=release_is_cache,
                         expect_maker=expect_maker)
    out["problems"] += vo["problems"]
    # ★★本人性の失敗も、問いとして持ち回る★★（2026-09-10・CodexのP0）
    #   ★直す前は `vo` の中に置き去りだった★ので、
    #   後段の合流に一度も届かなかった。
    out.setdefault("read_questions", []).extend(
        vo.get("read_questions") or [])
    # ★★本人性確認で読んだ機種ページの日付・「未定」も、見直しと同じ決まりで待ち行列に書き、材料集めの前に2AIの判断を通す★★
    #   （Codex review438 の1・439 の3・440 の1・441 の1〜3＝見直しで取れず、ここで初めて読めた晩に、判断を通さず進んだり、
    #   古い日付が残ったり、永久停止の判定に入ったりした）。★書き方は _absorb_page_read／_absorb_undecided の1か所★
    _pr_pd = vo.get("page_read") or {}       # ★機種名・メーカーの照合を通ったときだけ付く★（新台の範囲外でも付く）
    _mid_pd = str(_pr_pd.get("dmm_machine_id") or "")
    _und_pd = vo.get("release_undecided")
    if _und_pd:
        if page_day_work is not None and _mid_pd:
            _absorb_undecided(page_day_work, _mid_pd, _und_pd if isinstance(_und_pd, str) else "",
                              calendar_day(page_day_work))
        out["blocked"].append("導入日が未定です（本人性確認の機種ページ・RELEASE_TBD）")
        return out
    if page_day_work is not None and _mid_pd:
        page_day_work.pop("release_tbd", None)
        page_day_work["release_checked"] = _pend._today()
        _asked_pd = _absorb_page_read(page_day_work, _mid_pd, _pr_pd, runs=page_day_runs)
        if _asked_pd == "page":
            out["blocked"].append(f"機種ページの導入日 {_pr_pd.get('release_date')} が正しいかを2AIに聞いたので、"
                                  "答えを待ちます（RELEASE_ASK_2AI）")
            return out
        # ★★年月までの機種ページで、別の月のカレンダーの日付を2AIに聞いた晩は、答えを待つ★★（代役 review446＝聞いたまま
        #   機種ページの古い月で記事を作った）。同じ月なら記事の月は正しいので進める（範囲外なら下の保留）
        _cal_ask = calendar_day(page_day_work) if (_asked_pd == "calendar" and page_day_work) else ""
        if _cal_ask and not _cal_ask.startswith(str(_pr_pd.get("release_date") or "")):
            out["blocked"].append(f"機種ページは {_pr_pd.get('release_date')} まで、DMMの導入カレンダーは {_cal_ask} です。"
                                  "どちらが正しいかを2AIに聞いたので、答えを待ちます（RELEASE_ASK_2AI）")
            return out
        # ★★初めての晩に「新台の範囲外」で落ちた日付は、2AIの判断が無ければ永久に止めず、翌晩に聞く★★（Codex review442 の1＝
        #   初めての晩は聞かない決まりなので、外すと聞く機会が無かった）
        import release_verdict as _rv_h
        #   ★年月までの機種ページでカレンダーの日付を聞いた晩も同じ★（Codex review443 の2）。
        #   ★導入3日前より先で範囲外の日付は、範囲より先の月なので _future_h が待たせる★（代役 review447）
        _d_h = str(_pr_pd.get("release_date") or "")
        _oor_h = any("新台の範囲外" in str(p_) for p_ in vo.get("problems") or [])
        # ★★年月までの機種ページで、カレンダーに日付（2日以内に見た）があり、2AIの判断がまだ無ければ、
        #   導入3日前より先でも外さずに待つ★★（代役 review445＝機種ページの古い月で毎晩外され、毎朝🔴が出た）。
        #   聞くのは導入3日前を過ぎてから（_absorb_page_read）
        _cal_h = calendar_day(page_day_work) if page_day_work else ""
        _mo_hold = bool(len(_d_h) == 7 and not _pr_pd.get("release_from_calendar") and _cal_h
                        and _rv_h.month_verdict(_mid_pd, _cal_h, _d_h) == "")
        # ★★延期で新台の範囲より先へずれた導入日は、永久に外さず範囲に入るまで待つ★★（代役 review447＝外すと、
        #   カレンダーが古い日付を出している間は毎晩入れ直して外し、毎朝🔴が出た）。遠いあいだ番兵は黙る（PRE_RELEASE_QUIET）
        _future_h = bool(_d_h) and not _pr_pd.get("release_from_calendar") and _d_h[:7] > _pend._today()[:7]
        if _oor_h and (_asked_pd == "calendar" or _mo_hold or _future_h or (
                len(_d_h) == 10 and not _pr_pd.get("release_from_calendar")
                and _rv_h.verdict(_mid_pd, _d_h) == "")):
            out["blocked"].append(
                f"機種ページの導入日 {_d_h} は新台の範囲外ですが、延期前の日付かもしれないので"
                + ("カレンダーの日付を2AIに聞いて答えを待ちます" if _asked_pd == "calendar"
                   else f"DMMの導入カレンダーの {_cal_h} を2AIが確かめるまで待ちます" if _mo_hold
                   else "新台の範囲に入るまで待ちます" if _future_h
                   else "翌晩に2AIへ聞きます")
                + "（RELEASE_HOLD）")
            return out
    # ★記事に載せるのは公式に書いてある年月★（渡された値ではない）
    release = vo["release"] or release
    # ★名前も公式（一覧カード）に書いてあるものを正とする★（Codex93回目の指摘2）
    if vo.get("identity_name") and vo["identity_name"] != name:
        _log(f"  機種名を公式の表記に合わせます: {name!r} → {vo['identity_name']!r}")
        name = vo["identity_name"]
        out["name"] = name
    # ★②その機種が既に登録されていないか★（2026-07-31・実際に二重登録できた）
    #   手順書には書いてあったが、実行器が呼んでいなかった。
    # ★名前・公式URL・型式名のどれか1つでも一致したら疑う★（2026-07-31・Codex指摘）
    #   型式名は新台では無いことが多いので、無いこと自体は警告にしない。
    # ★同定で読めた型式名も渡す★（2026-08-12・依頼166のP1）
    #   入口の切替直後は、同じ機種が旧URLとP-WORLDの2経路から入りうる。
    #   URLが違うのでURL一致では結べず、名前の書き方も揃わないことがある。
    #   ★これは「出典2件で採用した値」ではない★＝重複を見つけるためだけに使う。
    _ident_codes = []
    _ev = vo.get("identity_evidence") or {}
    for slug, ename, why in _cd.find_duplicates(
            name, official_urls=[official_url],
            model_codes=_ident_codes or None):
        out["problems"].append(
            f"既に登録されている疑い: slug={slug} name={ename}（{why}）"
            f"／新しいslugで作らず、更新タスクで直すこと")
    # ★slugを先に決めてから材料を集める★（2026-08-14・依頼189）
    #   メーカー欄が「分からない」ときに、**この機種の控え**を見るため。
    #   以前は材料集めのあとで slug を決めていたので、控えを引けなかった。
    out["slug"] = _ba.slug_from_url(official_url)
    # ★★本番では試験用の名前（zzz_）で新台を作らない★★（2026-10-02・Codex review211）＝
    #   試験の残骸の掃除が「zzz_ は必ず試験のもの」を前提にしているため。
    if not zzz_slug_allowed(out["slug"]):
        out["blocked"].append(f"試験用の名前は本番では使えません: {out['slug']}")
        return out
    # ★DMMで確かめた機種名・導入日を材料集めへ渡す★
    #   （2026-08-17・Codex依頼229の指摘1）メーカー欄の控えを、
    #   **この機種のもの**だと突き合わせてから使うため。
    got = gather(name, maker, slug=out["slug"],
                 machine_name=vo.get("identity_name") or name,
                 release_date=str(vo.get("release") or ""))
    out["problems"] += got["problems"]
    # ★メーカー欄で決められなかったものは、その場で2AIへ聞く★
    #   （人が名簿に足すまで待たない。運営者の方針）
    # ★メーカーの質問は別に持つ★（2026-08-14・依頼190のP1）
    #   以前は ask_2ai へ足していたが、後段の checker_questions が
    #   **同じ配列を丸ごと上書き**するため消えていた。
    #   さらに材料不足だと台帳処理の前に終わるので、★ここで台帳へ入れる★。
    out["maker_questions"] = list(got.get("maker_questions") or [])
    out["lineage_questions"] = list(got.get("lineage_questions") or [])
    # ★例外的なメーカー関係を根拠に採否した事実を残す★（依頼226のCodex指摘）
    #   材料が足りずに早く終わるときも残す＝あとから由来を確かめられる。
    out["maker_relation_checks"] = list(
        got.get("maker_relation_checks") or [])
    # ★判断記録は「結果が出てから」書く★（2026-08-17・Codex依頼229の厚み）
    #   前はここで書いていたので、後段で転載照合に失敗しても・材料が採れなくても・
    #   公開が止まっても「材料に使った」と残った（記録が事実と違う）。
    #   実際に最後まで残ったURLと、記事を作れたかを入れて、出口で書く。
    def _write_relation_record(created: bool):
        rows = out.get("maker_relation_checks") or []
        if not (apply_it and rows):
            return
        alive = set(got.get("urls") or [])
        for _n in rows:
            # ★「材料に使った」ではなく「材料集めの最後まで残った」★
            #   （2026-08-17・Codex依頼230。そこから値が採用されたかは別）
            _n["eligible_at_collection_end"] = _n["url"] in alive
            _n["article_created"] = bool(created)
        p = write_maker_relation_record(out["slug"], name, rows)
        _log(f"  メーカー欄の採否を判断記録へ: {p or '★書けませんでした★'}")
    for _q in out["maker_questions"]:
        _log(f"  ★2AIに聞くこと（メーカー）: {_q['text'][:120]}")
        # ★メーカー表記の質問だけ見分けられるようにする★（依頼190）
        #   聞き方が違う（記事の原文ではなく名鑑と公式の会社情報を読む）ので、
        #   手順書の STEP 3-B-M へ確実に振り分けるため。
        if apply_it and not _record_question(out["slug"], name, _q["text"],
                                        key=_q.get("key"),
                                        code="ASK_2AI_MAKER"):
            out["problems"].append(
                f"メーカーの質問を台帳に載せられません: {_q.get('key')}")
    # ★★同じ出どころかの問いは、別の記録先へ案内する★★（2026-09-18）
    for _q in out["lineage_questions"]:
        _log(f"  ★2AIに聞くこと（同じ出どころか）: {_q['text'][:120]}")
        if apply_it and not _record_question(out["slug"], name, _q["text"],
                                        key=_q.get("key"),
                                        code="ASK_2AI_LINEAGE"):
            out["problems"].append(
                f"同じ出どころかの質問を台帳に載せられません: {_q.get('key')}")
    # ★公式が年月を出さない機種は、名鑑2票一致の月で先行記事にする★
    #   （2026-08-02・Codex47回目に条件つきで承認。山佐は導入年月が画像のみ）
    #   条件＝型式が一致した同じ2名鑑の月が一致（gatherが判定済み）。
    #   公式に年月がある時はそちらが正（この控えは使わない）。
    if got.get("directory_release") and not release \
            and any("登場年月が書かれていません" in p for p in out["problems"]):
        release = got["directory_release"]
        out["problems"] = [p for p in out["problems"]
                           if "登場年月が書かれていません" not in p]
        if not _nw.is_recent(release):
            out["problems"].append(f"登場年月が新台の範囲外です（{release}）")
        else:
            _log(f"  登場年月は名鑑2票一致の月を使用（先行記事）: {release}")
    # ★型式名でも重複を見る★（2026-07-31・Codex16回目）
    #   最初の重複検査は名前と公式URLしか渡していなかった。
    #   型式名は材料を集めて初めて分かるので、**分かった時点でもう一度見る**。
    #   「名前も公式URLも違うが、実は同じ型式」＝同じ機種を二重に作る経路だった。
    # ★観測値で見る★（2026-08-09・依頼130 P1-2。1出典しか無い型式でも
    #   「同じ型式の機種がすでにある」なら二重に作ってはいけない）
    if got.get("observed_model_code"):
        for slug, ename, why in _cd.find_duplicates(
                name, model_codes=[got["observed_model_code"]]):
            out["problems"].append(
                f"既に登録されている疑い: slug={slug} name={ename}"
                f"（型式名が同じ: {got['observed_model_code']} / {why}）"
                f"／新しいslugで作らず、更新タスクで直すこと")
    # ★★「材料なしで即終了」をやめた★★（2026-09-15・台帳#669）
    #   ★運営者の指示★＝機械的なところで止まっているものは、
    #   止まらずに2AIに回す。
    #   ★直す前★＝ここで返していたので、★2AIが確定させた値を合流させる
    #   （merge_into）より前★で終わっていた。
    #   ＝いちばん読めていない機種（＝2AIの助けがいちばん要る機種）で、
    #   2AIの答えが使われないまま毎晩同じ所で止まっていた。
    #   ★いまは最後に1回だけ判定する★（usable_material）。
    #   ★「下流と同値」ではない★（2026-09-15・Codexの指摘）＝
    #   下流は旧枝の終了処理（問いの配布・台帳・止めた理由・記録）を
    #   **含んだうえで**、2AIの確定値の合流・出典の確かめ直し・
    #   設定段数の数え直し・チェッカーの問いを**足して**通る。
    #   ★順番も変わる★（旧: 台帳→止めた理由／新: 止めた理由→台帳）。
    # ★材料の形は、使う側でも保証する★（2026-09-15・台帳#669）
    #   ★足りない項目を埋める★＝部分的な辞書（truthy）でも落ちない。
    mat = normalize_material(got.get("material"))
    # ★2AIで突き合わせて確定した値を材料に足す★（2026-08-09・台帳#273）
    #   機械の抽出は「載っているのに読めない」が普通に起きる（実測: パリピ孔明は
    #   名鑑4件すべてに天井の記述があるのに4件とも採れなかった）。
    #   手順書には2AI突き合わせ（STEP 3-B）があるのに、**確定した値を
    #   受け取る場所が無かった**ので、読めない機種は永久に空のままだった。
    #   ★機械が採れている項目は上書きしない★／記録できるのは対話セッションだけ。
    # ★★先に空で用意する★★（2026-09-08）＝下の `try` や `if _added:` を
    #   通らない機種（確定値がまだ1件も無い＝ほとんどの新台）でも、
    #   後段で読むので、ここに無いと NameError でタスクごと落ちる。
    _rv_review = []
    try:
        # ★★公開直前に、その機種の控えだけ取り直して確かめる★★
        #   （2026-08-24・Codexの8回目）
        #   ★控えの読み直しは、保存されたURLと引用を信じている★ので、
        #   控えを手で書き換えられたら偽の引用でも通る。
        #   ★全件はやらない★＝いま書こうとしている機種だけ・出典は各1回。
        # ★確かめ済みの名前とURLを渡す★（2026-08-24・Codexの9回目）
        #   まだ一覧に無い新台は、控えだけでは機種名を引けない。
        #   ★★止めるものと、2AIへ回すものを分ける★★
        #     （2026-09-08・台帳#585・運営者の承認）
        # ★★合流の前に確かめる★★（2026-11-24・Codexの2回目の指摘3）＝
        #   引用か根拠がページから消えた項目（gone）を合流させないため。
        #   合流のあとで外すと、確定値に道を譲って消えた機械の行が戻らない。
        #   ★確定値が無い機種は reverify の中で何もせず返る★（取りに行かない）
        _rvd = _cv.reverify(out["slug"], name=name,
                            official_url=official_url, detail=True)
        # ★★引用か根拠がページから消えた値は、2AIが答えるまで載せない★★
        #   （2026-11-24・Codexの指摘1＝出典が訂正済みの古い値を初公開で載せうる）
        #   ★機種ごとは止めない★（その値の箱が「未確認」になるだけ）
        _rv_gone = list(_rvd.get("gone") or [])
        _added = _cv.merge_into(mat, out["slug"], skip=_rv_gone, rows=_rvd.get("rows"))
        # ★止める理由は、実際に合流させた項目の問題だけ★（Codexの6回目・7回目の指摘1）＝
        #   今夜は使わない控えの問題は止めずにログへ残す（関係ない公開まで止まった）
        _rv_bad = _cv.used_invalid(_rvd, _added)
        _rv_unused = [m for m in (_rvd.get("invalid") or []) if m not in _rv_bad]
        if _rv_unused:
            _log("  （お知らせ）今夜は使わない確定値の控えに問題があります: "
                 + " / ".join(_rv_unused[:3]))
        _rvd = dict(_rvd, invalid=_rv_bad)
        if _added or _rv_gone:
            if _added:
                _log("  2AIで確定した値を材料に足しました: " + " / ".join(_added))
            if _rv_gone:
                _log("  出典から記録した文が消えた値は、2AIが答えるまで載せません: "
                     + " / ".join(_rv_gone))
            _rv = _rvd.get("invalid") or []
            # ★2AIへ回すものは、あとで ask_2ai へ足す★
            #   （ask_2ai はここより後で作られるので溜めておく）
            _rv_review = list(_rvd.get("review") or [])   # ★上で空に用意済み★
            if _rv:
                out["problems"] += [
                    f"CONFIRMED_VALUES_UNREADABLE: 控えを確かめ直せません: {x}"
                    for x in _rv]
                _log("  ★控えの再確認で問題★: " + " / ".join(_rv[:3]))
            if _rv_review:
                _log("  出典のページが変わっています（2AIへ回します）: "
                     + " / ".join(_rv_review[:3]))
    except Exception as e:                # noqa: BLE001
        # ★読めないことを黙って「無い」にしない★
        # ★★読めないときは止める★★（2026-08-24・Codexの6回目）
        #   ★直す前は「問題」に足すだけで、停止条件に入っていなかった★ので、
        #   控えが読めなくても**機械が採れた分だけで記事を作って公開**していた。
        #   ＝2AIが確定させた値が抜けた記事が、黙って世に出る。
        out["problems"].append(
            f"CONFIRMED_VALUES_UNREADABLE: 2AIの確定値を読めません:"
            f" {type(e).__name__}: {e}")
    # ★★「採れていない設定」を数え直す★★（2026-08-28・本番で誤記）
    #   ★2AIで確定した値は、ここまでで初めて材料に入る★ので、
    #   集めた時点の一覧のままでは「載せているのに載せていない」と
    #   報告してしまう（実際に読者向けの注記まで嘘になっていた）。
    #   ★try の外に置く★＝控えが読めなかった晩でも報告は出す。
    mat["setting_labels_unconfirmed"] = _sl.unconfirmed_labels(
        mat.get("setting_labels_seen"), mat.get("adopted"))
    for _lb in mat["setting_labels_unconfirmed"]:
        out["problems"].append(
            f"設定{_lb}: 出典に出てくるが値が確認できていません"
            "（設定の段数を誤る恐れ）")
    out["adopted"] = sorted(field_label(k) for k in mat["adopted"])
    out["held"] = sorted(field_label(k) for k in mat["need_third"])
    out["thin"] = sorted(field_label(k) for k in mat["thin"])
    # ★型式名だけでは「材料あり」と数えない★（2026-08-02・Codex29回目の副作用対策）
    #   型式名は identity の正本として adopted に入れるが、
    #   それしか無い記事（スペックも天井も無い）を作ってはいけない。
    # ★天井・AT・CZの採用分も材料に数える★（2026-08-03・Codex57回目。
    #   基本スペック直下しか見ておらず、天井などが2媒体一致していても
    #   「材料なし」で記事を永久に作れなかった）
    # ★機械が決められないことは、質問として持ち回る★（2026-08-12・運営者決定）
    #   黙って空にすると誰も気づかないまま、その欄は永久に埋まらない。
    #   ①ここで質問を出す ②2AIが答えて confirmed_values へ記録する
    #   ③公開まで答えが出なければ台帳へ＝翌朝のまとめメールで知らせる
    out["ask_2ai"] = _ba.checker_questions(mat)
    # ★★出典の引用の周りが変わったものを2AIへ回す★★
    #   （2026-09-08・台帳#585）★溜めておいたものをここで足す★＝
    #   `ask_2ai` は上の行で丸ごと作り直されるので、先に足すと消える。
    out["ask_2ai"] += review_questions(_rv_review)
    # ★★型のついた読み取り失敗を、そのまま問いにする★★
    #   （2026-09-10・CodexのP0）★文言の名簿を通さない★＝
    #   新しい失敗の言い回しでも、必ず2AIに届く。
    _deliver_read_questions(out, got)
    # ★★機械が読めなかったものも、必ず質問にする★★（2026-08-29・本筋）
    #   ★これが無かったので、出典は取れているのに毎晩「採用=0項目」で
    #     終わっていた★（実測：16日間・25回試して2機種とも記事にならず）。
    #   ★足す順に意味がある★＝`checker_questions` は配列を丸ごと返すので、
    #   先に足すと消える（2026-08-14・依頼190のP1と同じ穴）。
    # ★読む先はその機種のページ全部★（2026-09-08・本体だけ渡すのをやめた）
    out["ask_2ai"] += _ba.unresolved_questions(
        out["problems"], got.get("all_urls") or got.get("urls") or [],
        complete=bool(got.get("all_urls_complete")))
    for q in out["ask_2ai"]:
        # ★★切らない★★（2026-09-08・Codexの指摘3）
        #   ★直す前は160字で切っていた★＝読む先は問いの末尾にあるので、
        #   ★いちばん質問が要る機種でURLが1本も残らなかった★。
        #   読む相手は2AIなので、長さより欠けないことが大事。
        _log(f"  ★2AIに聞くこと: {q}")
    usable_mat = usable_material(mat)
    if not usable_mat:
        out["problems"].append("採用できた材料がありません（記事を作りません）")
    # ★②同定に関わる問題があれば、材料が採れていても作らない★
    out["blocked"] = _blocking(out["problems"])
    if out["blocked"] or not usable_mat:
        _write_relation_record(created=False)
        # ★★止めるときこそ、問いを台帳へ★★（2026-09-10・CodexのP0）
        if apply_it:
            _ledger_questions(out, name)
        for b in out["blocked"]:
            _log(f"  ★止めました: {b[:140]}")
        if apply_it:
            _remember(name, official_url, maker, release, out["problems"])
        else:
            _log("（下見）待ち行列には触りません")
        _log(f"=== 機種の処理終了（作らず）: {name} ===")
        return out
    # ★2AIの答えが出ないまま公開まで来たらメールで知らせる★
    #   （2026-08-12・運営者決定「困ったら2AI、それでも無理ならメール」）
    #   ★公開より先に載せる★（2026-08-12・依頼163の2）＝公開の途中で落ちても
    #   質問が残る。台帳は同じ題を重ねないので、毎晩鳴ることはない。
    if apply_it:
        _ledger_questions(out, name)
    machine = _ba.build_machine(out["slug"], name, maker, official_url, release, mat)
    detail = _ba.build_detail(out["slug"], name, release, mat, machine_row=machine)
    out["preview"] = {"machine": machine, "detail": detail,
                      # ★下見と本番で出るものを揃える★（Codex93回目の指摘9）
                      "identity_binding": vo.get("identity_binding")
                      or "OFFICIAL_PRODUCT_PAGE",
                      "identity_evidence_ref": _evidence_ref(vo)}
    if apply_it:
        # ★公開は専用の経路だけ★（2026-07-31・Codexと相談した案B）
        #   ページを先に置き、最後に一覧へ足す。既存ページは1枚も触らない。
        # ★枠を使うのは公開部の中、最初の書き込みの直前★（Codex20回目）
        #   ここで使うと、途中公開・監査・早見表のずれで断られたときにも
        #   その日の枠が消えていた。
        res = _pub.publish_from_material(
            out["slug"], name, maker, official_url, release, mat,
            apply_it=True, before_write=before_write,
            # ★どの公式ページで本人性を確かめたかを残す★（台帳#209）
            identity_binding=vo.get("identity_binding")
            or "OFFICIAL_PRODUCT_PAGE",
            identity_evidence_ref=_evidence_ref(vo),
            # ★公開部が「途中」の目印を消す前に引き継ぐ★（Codex22回目）
            #   あとから作ると、その間に止まったときに目印がどこにも無くなる。
            on_written=lambda sl: _mark_push_pending(sl, "", "WRITTEN"))
        out["wrote"] = res["wrote"]
        out["problems"] += res["problems"]
        if res["problems"]:
            out["blocked"] = res["problems"]
            _write_relation_record(created=False)
            return out
        _log(f"公開しました: {out['slug']} / 書いたファイル{len(out['wrote'])}件 "
             + " ".join(os.path.relpath(w, BASE).replace(os.sep, "/")
                        for w in out["wrote"]))
        # ★待ち行列から外すのは push が通ってから★（2026-07-31・Codex17回目）
        #   ここで外すと、関所やpushで止まったとき
        #   「待ち行列にも無い・手元だけ変わっている」状態になり、
        #   翌日の実行が残骸で止まって、誰も気づかないまま進まなくなる。
        out["pending_id"] = pending_id
    _write_relation_record(created=bool(out.get("wrote")))
    _log(f"=== 機種の処理終了: {name} / 止めた理由{len(out['blocked'])}件 "
         f"/ 問題{len(out['problems'])}件 ===")
    return out


# ---------------------------------------------------------------- selftest

def _review_reaches_ask():
    """★2AIへ回すぶんが `ask_2ai` に届くか、通しで確かめる★

    （2026-09-08・Codexの指摘）
    戻り値: True=届いた / False=届かない / None=通しの経路まで行けなかった
    ★None を「合格」にしない★＝経路に届かないまま緑になるのを防ぐ。
    """
    import confirmed_values as _cv2
    _keep = (globals().get("verify_official"), globals().get("gather"),
             _cv2.merge_into, _cv2.reverify)
    try:
        globals()["verify_official"] = lambda *a, **k: {
            "problems": [], "release": "2026-09-30",
            "identity_name": "", "identity": {}}
        globals()["gather"] = lambda *a, **k: {
            "problems": [], "urls": [], "model_code": None,
            "material": {"adopted": {}, "ceilings": {"adopted": []},
                         "need_third": [], "setting_labels_seen": [],
                         "thin": []},
            "maker_questions": [], "lineage_questions": [],
            "maker_relation_checks": [],
            "observed_model_code": None}
        _cv2.merge_into = lambda mat, slug_, skip=(), rows=None: ["ceiling"]
        _cv2.reverify = lambda slug_, **kw: {
            "invalid": [],
            "review": ["a / ceiling: 引用の周りが変わっています",
                       "b / at: 引用の周りが変わっています",
                       "c / cz: 引用の周りが変わっています"]}
        got = run_one("L試験機", "https://m.example/products/slot/zzz/",
                      "m", "2026-09")
    except Exception:                                        # noqa: BLE001
        return None
    finally:
        globals()["verify_official"] = _keep[0]
        globals()["gather"] = _keep[1]
        _cv2.merge_into, _cv2.reverify = _keep[2], _keep[3]
    asks = [str(x) for x in (got.get("ask_2ai") or [])]
    hit = [x for x in asks if "引用の周りが変わっています" in x]
    if not hit:
        return False
    # ★3件とも届いているか★（先頭1件だけ残す壊し方を落とす）
    return len(hit) == 3


def _counter_split_tests(t) -> None:
    """★液晶／実の但し書きつきで割れた天井は、候補ごとに2AIへ聞く★（2026-12-09・Codex review374 の3・4）"""
    nt = [{"jp": "ゲーム数天井", "why": "出典が食い違っています",
           "candidates": [{"amount": 600, "counted": "通常時", "count_note": "液晶G数", "urls": ["https://example.invalid/a"],
                           "field": "ceiling#game-600-aaaaaa"},
                          {"amount": 800, "counted": "通常時", "count_note": "実G数", "urls": ["https://example.invalid/b"],
                           "field": "ceiling#game-800-bbbbbb"}]}]
    q = counter_split_questions(nt)
    t("★★但し書きつきで割れた天井は、候補ごと（数・但し書き・URL）の問いになる★★",
      len(q) == 1 and "600" in q[0] and "800" in q[0] and "液晶G数" in q[0] and "https://example.invalid/b" in q[0]
      and "ceiling#game-600-aaaaaa" in q[0] and "ceiling#game-800-bbbbbb" in q[0] and "ceiling#lcd" not in q[0])
    _qb = counter_split_questions([{**nt[0], "candidates": [{**nt[0]["candidates"][0], "amount": 600, "benefit": "AT"},
                                                            {**nt[0]["candidates"][0], "amount": 600, "benefit": "ボーナス",
                                                             "field": "ceiling#game-600-bonus1"}]}])
    _qb_parts = _qb[0].split(" ／ ") if len(_qb) == 1 else []
    t("★★候補ごとに恩恵と項目名の組を添える（恩恵だけ違う候補を見分けられる）★★（review386・387・388）",
      any("恩恵＝AT" in x9 and "ceiling#game-600-aaaaaa" in x9 and "ボーナス" not in x9 for x9 in _qb_parts)
      and any("恩恵＝ボーナス" in x9 and "ceiling#game-600-bonus1" in x9 and "aaaaaa" not in x9 for x9 in _qb_parts))
    t("★★名簿に無い数え方の但し書き（液晶上のゲーム数／実ゲーム数・前兆込み）で割れた天井も問いにする★★（review388 の1）",
      len(counter_split_questions([{"jp": "x", "candidates": [
          {"amount": 600, "count_note": "液晶上のゲーム数", "field": "ceiling#a1"},
          {"amount": 600, "count_note": "実ゲーム数・前兆込み", "field": "ceiling#a2"}]}])) == 1)
    t("★★但し書き（前兆込み）つきで割れた天井も問いにする★★（review377 の4 を 2026-12-12・review391 で改めた）",
      len(counter_split_questions([{"jp": "x", "candidates": [{"amount": 600, "count_note": "前兆込み"},
                                                              {"amount": 800, "count_note": "前兆込み"}]}])) == 1)
    t("★★候補が全部その項目名で記録済みなら、割れた天井の問いを出さない★★（review379 の4）",
      counter_split_questions(nt, frozenset({"ceiling#game-600-aaaaaa", "ceiling#game-800-bbbbbb"})) == []
      and len(counter_split_questions(nt, frozenset({"ceiling#game-600-aaaaaa"}))) == 1)
    t("★★正しい方を記録し、誤りの方を読み違いと控えたら問いを出さない★★（review380 の3）",
      counter_split_questions(nt, frozenset({"ceiling#game-600-aaaaaa"}),
                              {"ceiling#game-800-bbbbbb": {"https://example.invalid/b"}}) == [])
    t("★★候補が1つだけ（1出典）の保留は、液晶／実の問いにしない★★（エージェントの指摘）",
      counter_split_questions([{**nt[0], "candidates": nt[0]["candidates"][:1]}]) == [])
    t("★★読み違いの控えは、控えた後に増えた読んだ先までは覆わない★★（review381 の3）",
      len(counter_split_questions(nt, frozenset({"ceiling#game-600-aaaaaa"}),
                                  {"ceiling#game-800-bbbbbb": {"https://example.invalid/z"}})) == 1)
    nt3 = [{**nt[0], "candidates": [{**nt[0]["candidates"][0], "old_fields": ["ceiling#game-600-plain"]},
                                    {**nt[0]["candidates"][1], "old_fields": ["ceiling#game-600-plain"]}]}]
    t("★★前の名前を候補どうしが共有していれば、その記録1件で答え済みにしない★★（review381 の2）",
      len(counter_split_questions(nt3, frozenset({"ceiling#game-600-plain"}))) == 1)
    _q_ce = counter_split_questions([{"candidates": [
        {"amount": 600, "field": "ceiling#game-600-x", "count_note": "前兆込み", "benefit": "AT", "certainty": "濃厚",
         "urls": ["https://example.invalid/a"]},
        {"amount": 600, "field": "ceiling#game-600-y", "count_note": "前兆込み", "benefit": "AT", "certainty": "確定",
         "urls": ["https://example.invalid/a"]}]}])
    t("★★割れた天井の問いの候補に確度を添える（「AT濃厚」と「AT確定」を見分ける）★★（review400 の2）",
      len(_q_ce) == 1 and "確度＝濃厚" in _q_ce[0] and "確度＝確定" in _q_ce[0])
    _q_cn = counter_split_questions([{"candidates": [
        {"amount": 600, "field": "ceiling#game-600-p", "count_note": "設定変更時のみ", "benefit": "AT", "urls": ["https://example.invalid/a"]},
        {"amount": 800, "field": "ceiling#game-800-q", "count_note": "", "benefit": "AT", "urls": ["https://example.invalid/a"]}]}])
    t("★★割れた天井の問いに、但し書きが適用の条件なら reset#… で記録して ceiling の候補を控える案内を添える★★（review403 の1・2・404 の4）",
      len(_q_cn) == 1 and "reset#" in _q_cn[0] and "条件つきの候補は ceiling_dismiss.py --apply で控えてください" in _q_cn[0]
      and "どの項目にも記録しないでください" in _q_cn[0] and "通常の天井の候補（機械が採った天井を含む）は ceiling の項目名で記録" in _q_cn[0])
    _q_nl = [{"candidates": [
        {"amount": 600, "field": "ceiling#game-600-p", "old_fields": ["ceiling#game-600-plain"], "noteless_field": "ceiling#game-600-plain",
         "count_note": "設定変更時のみ", "benefit": "AT", "urls": ["https://example.invalid/a"]},
        {"amount": 800, "field": "ceiling#game-800-q", "count_note": "", "benefit": "AT", "urls": ["https://example.invalid/b"]}]}]
    t("★★但し書きを読む前の「但し書きなし」の記録だけでは、但し書きのある候補を答え済みにしない（控えなら答え済み）★★（review404 の2）",
      len(counter_split_questions(_q_nl, done={"ceiling#game-600-plain", "ceiling#game-800-q"})) == 1
      and counter_split_questions(_q_nl, done={"ceiling#game-800-q"},
                                  dismissed={"ceiling#game-600-plain": ["https://example.invalid/a"]}) == [])
    _q_one = [{"candidates": [
        {"amount": 600, "field": "ceiling#game-600-p", "old_fields": ["ceiling#game-600-plain"], "noteless_field": "ceiling#game-600-plain",
         "count_note": "設定変更時のみ", "benefit": "AT", "urls": ["https://example.invalid/a", "https://example.invalid/b"]}]}]
    t("★★2語でない但し書きの候補は1つでも問いにする（但し書きなしの前の記録だけでは答え済みにしない）★★（review405 の2）",
      len(counter_split_questions(_q_one, done={"ceiling#game-600-plain"})) == 1
      and counter_split_questions(_q_one, done={"ceiling#game-600-p"}) == []
      and counter_split_questions([{"candidates": [{"amount": 600, "field": "ceiling#game-600-z", "count_note": "液晶G数",
                                                     "urls": ["https://example.invalid/a"]}]}]) == [])
    _mbq = missing_benefit_questions([{"jp": "天井", "amount": 500, "unit": "G", "field": "ceiling#game-500-m",
                                       "record": {"kind": "GAME", "amount": 500, "unit": "G", "after_event": "設定変更",
                                                  "count_note": "モードAのみ"}, "urls": ["https://example.invalid/m"]}])
    _mbr = _cl.compare([{"url": "https://nana-press.com/mq", "host": "nana-press.com", "ok": True,
                         "ceilings": _cl.conditional_ceilings("設定変更後は500G（モードAのみ）に短縮。")}])["missing_benefit"]
    _mbrq = missing_benefit_questions(_mbr)
    t("★★本番の行（compare が作った恩恵の分からない天井）でも、2語でない但し書きならほかの条件の案内を添える★★（review406 の1）",
      len(_mbrq) == 1 and "但し書き（モードAのみ）がモード・上位STなどのほかの条件なら" in _mbrq[0])
    _mbs8 = missing_benefit_questions(_cl.compare([{"url": "https://nana-press.com/ms", "host": "nana-press.com", "ok": True,
                                                    "ceilings": _cl.conditional_ceilings("モードA限定で、設定変更後は1,000Gに短縮。")}])
                                      ["missing_benefit"])
    _q410 = counter_split_questions([{"jp": "ゲーム数天井", "why": "w", "candidates": [
        {"amount": 800, "counted": "AT間", "count_note": "前兆込み", "field": "ceiling#a", "urls": ["https://nana-press.com/a"]},
        {"amount": 800, "counted": "AT間", "count_note": "前兆を含む", "field": "ceiling#b", "urls": ["https://pachiseven.jp/b"]}]}])
    t("★★値が同じで但し書きの書き方だけが違う候補の片づけ方（1つを記録・残りは控える）を問いに書く★★（review410 の2）",
      len(_q410) == 1 and "但し書きの書き方だけが違う候補" in _q410[0])
    t("★★恩恵の問いで、条件の但し書きの候補は控える手順まで書く★★（review411 の2）",
      len(_mbrq) == 1 and "ceiling_dismiss.py --apply で控えないと翌晩また聞かれます" in _mbrq[0])
    t("★★恩恵の問いに原文の1文を添える（手前の限定を2AIが読める）★★（review408 の1）",
      len(_mbs8) == 1 and "原文の文＝「" in _mbs8[0] and "モードA限定で" in _mbs8[0])
    t("★★恩恵の問いでも、2語でない但し書きならほかの条件の案内を添える★★（review405 の1）",
      len(_mbq) == 1 and "どの項目にも記録しないでください" in _mbq[0]
      and "どの項目にも記録しないでください" not in missing_benefit_questions([
          {"jp": "天井", "amount": 500, "unit": "G", "field": "ceiling#game-500-n",
           "record": {"kind": "GAME", "amount": 500, "unit": "G", "after_event": "設定変更", "count_note": "液晶G数"},
           "urls": ["https://example.invalid/m"]}])[0])
    # ★重なった前の名前の控えで外した候補は、問いでも答え済み★（review398 の3）
    _q_sh = [{"candidates": [
        {"amount": 600, "field": "ceiling#game-600-a", "old_fields": ["ceiling#game-600-old"], "count_note": "実消化ベース",
         "urls": ["https://example.invalid/a", "https://example.invalid/b"]},
        {"amount": 600, "field": "ceiling#game-600-b", "old_fields": ["ceiling#game-600-old"], "count_note": "液晶上のゲーム数",
         "urls": ["https://example.invalid/c"]}]}]
    _q_d = {"ceiling#game-600-old": ["https://example.invalid/a", "https://example.invalid/b"]}
    t("★★重なった前の名前の控えに収まるのが1つの候補だけなら、その候補は答え済み（ほかの候補を記録すれば問いは出ない）★★（review398 の3）",
      counter_split_questions(_q_sh, done={"ceiling#game-600-b"}, dismissed=_q_d) == []
      and len(counter_split_questions(_q_sh, done={"ceiling#game-600-b"}, dismissed={})) == 1
      and len(counter_split_questions(_q_sh, done={"ceiling#game-600-b"},
                                      dismissed={"ceiling#game-600-old": ["https://example.invalid/a", "https://example.invalid/b",
                                                                          "https://example.invalid/c"]})) == 1)
    _adp = {"adopted": [{"amount": 600, "_fields": ["ceiling#game-600-aaaaaa"], "_urls": ["https://example.invalid/a"]},
                        {"amount": 900, "_fields": ["ceiling#game-900-dddddd"], "_urls": ["https://example.invalid/d"]}]}
    t("★★読み違いと控えた天井を材料から外す（読んだ先が収まるときだけ）★★（review381 の4）",
      drop_dismissed_adopted(_adp, {"ceiling#game-600-aaaaaa": {"https://example.invalid/a"}}) == ["ceiling#game-600-aaaaaa"]
      and [c9["amount"] for c9 in _adp["adopted"]] == [900]
      and drop_dismissed_adopted(_adp, {"ceiling#game-900-dddddd": {"https://example.invalid/x"}}) == [])
    nt2 = [{**nt[0], "candidates": [{**nt[0]["candidates"][0], "field": "ceiling#game-600-cccccc",
                                     "old_fields": ["ceiling#game-600-aaaaaa"]}, nt[0]["candidates"][1]]}]
    t("★★出典の順番で名前が変わっても、原文別の名前で記録済みなら答え済み★★（review380 の3）",
      counter_split_questions(nt2, frozenset({"ceiling#game-600-aaaaaa", "ceiling#game-800-bbbbbb"})) == [])
    t("　（対照）但し書きの無い食い違いは今までどおり問いにしない",
      counter_split_questions([{"jp": "x", "candidates": [{"amount": 1}, {"amount": 2}]}]) == [])
    import inspect as _i
    t("　（配線）天井の保留を読む所が、この問いを read_questions へ足している",
      "counter_split_questions(got[\"material\"][\"ceilings\"][\"need_third\"], _cs_done, _cs_dis)" in _i.getsource(_i.getmodule(counter_split_questions))
      and "drop_dismissed_adopted(got[\"material\"][\"ceilings\"], _cs_dis)" in _i.getsource(_i.getmodule(counter_split_questions)))
    rq = missing_benefit_questions([{"jp": "ゲーム数天井", "amount": 300, "unit": "G", "counted": "AT間",
                                     "record": {"kind": "GAME", "after_event": "設定変更", "counted": "AT間",
                                                "count_note": "液晶ゲーム数"}, "urls": [], "field": "ceiling#x"}])
    t("★★設定変更後の天井の記録の案内にも、但し書き（count_note）を引き継ぐ★★（review374 の4）",
      any("count_note=液晶ゲーム数" in str(x) for x in rq))


def selftest() -> int:
    """★試験の間だけ本番のログを止め、★必ず戻す★★（2026-09-13・台帳#655）

    ★決まりは1か所★＝`selftest_log_guard`（5本が同じ形なので、
    1本ずつ書くと必ずどれかが食い違う）。
    """
    import selftest_log_guard as _slg
    # ★名鑑一覧は断られる前の形の写しで試す★（2026-11-04・directory_index.catalogs_before_refusal）
    import directory_index as _di_cb
    with _di_cb.catalogs_before_refusal():
        return _slg.run_selftest(globals(), _selftest_body)


def _selftest_body() -> int:
    import inspect
    _pub.selftest_marks_on()            # ★この試験で置く目印は試験用の札つき★
    results = []
    nl = chr(10)

    # ★★試験は本番の控えを読まない★★（2026-08-22・実際に落ちて分かった）
    #   ★直す前に起きたこと★＝
    #     maker_identity_cache.load() は**控え全件**を検査する。
    #     試験の中ではメーカー名簿や出典まわりを偽物へ差し替えているので、
    #     ★本番に実在する控えがその偽物に引っかかって例外になり★、
    #     まったく関係のない試験（L試験機の下見）が KeyError で落ちた。
    #     実際の文言＝「期待 kyoraku ／名鑑「京楽」→ （不明）」
    #     ＝偽の名簿では京楽を引けないだけで、本番では通っている控え。
    #   ＝★試験の結果が本番のデータ次第で変わる★という重い欠陥。
    #     dmm_5073 の控えを1件足しただけで CI 再現が赤くなった。
    #   ★空の置き場を指す★＝読んでも書いても本番に触らない。
    import tempfile as _tf_mic
    _mic_keep_store = _mic.STORE
    _mic.STORE = os.path.join(_tf_mic.mkdtemp(prefix='uchi_mic_'),
                              'maker_identity_cache.json')

    def t(name, cond):
        results.append((name, bool(cond)))
        print(("✅" if cond else "❌") + " " + name)

    _counter_split_tests(t)
    # ★★試験では書かない／本番では必ず書く★★（2026-09-13・台帳#655）
    #   ★片方だけ確かめると、記録そのものを殺しても緑になる★（罠㊿）。
    #   ★本物の書き込み口を通す★＝書き込み先（log.py）だけを一時の場所へ
    #   向けて、本番と同じ道（別プロセスの起動まで）を通す。
    def _log_tests():
        import shutil as _sh
        import tempfile as _tf
        _tmp = _tf.mkdtemp(prefix="uchi_addlog_")
        _sink = os.path.join(_tmp, "logs", "add_machine_"
                             + __import__("datetime").date.today().isoformat()
                             + ".log")
        _keep = _lp.LOGS
        _lp.LOGS = os.path.join(_tmp, "logs")
        try:
            _log("試験の書き込み")
            t("★★試験の最中は、本番のログに書かない★★"
              "（★守りを壊して確かめる道具が何百回も動かすので、"
              "本物の1行が試験の山に埋もれて原因を追えなくなる★）",
              not os.path.exists(_sink))
            globals()["_IN_SELFTEST"] = False
            try:
                _log("本番の書き込み")
            finally:
                globals()["_IN_SELFTEST"] = True
            t("　（対照）本番では必ずログに書く"
              "（★書かないと、止まった晩に何が起きたか誰にも分からない★）",
              os.path.exists(_sink)
              and "本番の書き込み" in open(_sink, encoding="utf-8").read())
            # ★★ログが書けないときは「記録した」と言わない★★（2026-10-01・Codexの指摘）
            #   ★直す前は書けなくても成功扱い★＝待ち行列から候補を外し、どこにも残らなかった。
            _blocker = os.path.join(_tmp, "not_a_dir")
            open(_blocker, "w").close()           # ★ファイルなので、その下にフォルダを作れない★
            _lp.LOGS = os.path.join(_blocker, "logs")
            globals()["_IN_SELFTEST"] = False
            try:
                _ok_bad = _record_issue("zz_test", "structural", "MATERIAL",
                                        "TEST_CODE", "試験の題", "試験の中身")
            finally:
                globals()["_IN_SELFTEST"] = True
                _lp.LOGS = os.path.join(_tmp, "logs")
            t("★★ログが書けないときは、止まった理由を「記録した」と言わない★★"
              "（★書けたことにすると、待ち行列から候補を外してどこにも残らない★）",
              _ok_bad is False)
            # ★★既定値そのものも見る★★（2026-09-13・Codexの指摘）＝
            #   試験は自分で True／False を置き直すので、
            #   ★既定を True にされても上の2本は両方とも合格する★
            #   （本番では一切書かれなくなる）。
            t("★★通常の起動では、既定で本番のログに書く側★★",
              _SELFTEST_DEFAULT_WAS_OFF)
            # ★★試験が終わったら必ず戻す★★（2026-09-13・Codexの指摘）
            #   ★別のプロセスで動かす試験では見つからない★＝
            #   戻し忘れてもプロセスが終われば消えるので緑のまま。
            import selftest_log_guard as _slg2
            t("★★試験が終わったら、記録を止めた印を必ず戻す★★"
              "（戻さないと、別のコードから呼んだあと本番の記録が止まる）",
              _slg2.probe(globals()) == (True, True, True))
        finally:
            _lp.LOGS = _keep
            _sh.rmtree(_tmp, ignore_errors=True)

    _log_tests()

    real_find, real_read, real_lookup = _di.find, _sl.read_page, _mc.lookup
    # ★★試験でも材料のページは「器」で取る★★（2026-08-17・台帳#393）
    #   本番は材料集めの前に1回だけ取りに行く。偽物がそこを満たさないと
    #   「取れない／転送される」と判定されて全部落ちる。
    #   ★到達先は要求元と同じにする★（転送なしのページを模す）
    real_fetch = _fp.fetch
    _fp.fetch = lambda u, purpose="claim_material", get=None: _fp.FetchedPage(
        u, u, "<title>L試験機 スロット 新台 解析 | ちょんぼりすた</title>"
           "<div>機種名 L試験機</div>")

    def _MKC(k):
        """★偽の名鑑ページにも、本番の約束を守らせる★（2026-08-17・依頼230）

        本番の `lookup()` は、メーカーを期待して呼ばれたら**必ず**
        メーカー欄の判定（maker_check）を返す。偽物がそれを返さないと、
        ★関門を通らない形の偽物で関門を試す★ことになる（同じ失敗を3回した）。
        """
        m = k.get("expected_maker")
        if not m:
            return {}
        return {"maker_check": {"state": "MATCH", "seen": m, "expected": m,
                                "owners": [m]}}
    # ★転載照合は試験では常に成功扱い★（2026-08-02・Codex53回目の変更で
    #   取得失敗が「そのページを票から外す」ようになり、架空URLの試験が
    #   全部外されてしまうため。lineage_check 自体の挙動は同スクリプトの
    #   自己テストで確かめている）
    real_lc = _lc.check
    _lc.check = lambda urls: {"suspects": [], "checked": [],
                              "problems": [], "failed": []}
    # ★試験が本番の待ち行列を触らないようにする★（2026-07-31・実際に架空機種が入った）
    real_store = _pend.STORE
    _tmpdir = __import__("tempfile").mkdtemp(prefix="uchi_pend_")
    _pend.STORE = os.path.join(_tmpdir, "pending.json")
    # ★試験は本番の未pushの目印にも書かない★（2026-08-11・実際に汚した）
    #   push_after_publish は本物の目印を書くので、試験の slug が残ると
    #   **次の --apply が未完了公開として処理し、後続を止める**。
    real_mark = globals()["PUSH_PENDING"]
    globals()["PUSH_PENDING"] = os.path.join(_tmpdir, ".push-pending.json")
    # ★試験は本番の台帳にも書かない★（2026-08-11・依頼157のP1）
    #   局所で偽物に差し替えていたが、分類の回帰や待ち行列の保存失敗など
    #   別の経路から本物の _ledger が呼ばれうる。全体で差し替える。
    real_ledger = globals()["_record_issue"]
    _ledger_calls: list = []
    globals()["_record_issue"] = (
        lambda *a, **k: _ledger_calls.append((a, k)) or True)
    # ★試験は本番の日次ログにも書かない★（2026-08-01・実際に混入した）
    #   混入すると完了マーカーが末尾から離れ、番兵（task-watchdog）が
    #   「起動したが完走していない」と誤検知しうる。画面出力だけにする。
    real_log = globals()["_log"]
    globals()["_log"] = lambda m: print(f"[selftest-log] {m}")
    try:
        # ★★lookup は先に偽物へ★★（2026-09-15）＝名鑑が1件でも止まらなく
        #   なったので、ここから先は同定まで進む。本物のままだと架空のURLを
        #   本当に取りに行ってしまう（試験が外の世界に触れる）。
        _mc.lookup = lambda u, n, **k: {"url": u, "identity_ok": True,
                                        "model_code": "L1", "reason": "OK",
                                        **_MKC(k)}
        _di.find = lambda n, c=None: {"results": {
            "a": {"state": "FOUND", "url": "https://chonborista.com/1", "why": "",
                  "candidates": [], "surfaces": "1/1", "index_size": 9, "problems": []},
            "b": {"state": "HEALTHY_NO_MATCH", "url": None, "why": "載っていません",
                  "candidates": [], "surfaces": "1/1", "index_size": 9, "problems": []},
        }}
        g = gather("L試験機")
        t("★見つからない名鑑があっても、理由を残して進む★",
          len(g["urls"]) == 1 and any("HEALTHY_NO_MATCH" in p for p in g["problems"]))
        # ★見るのは「中身」★（2026-09-15・台帳#669）＝
        #   ★直す前は `material is None` で見ていた★が、None は
        #   「読み取り器に到達しなかった」という**入れ物の都合**であって、
        #   ★材料が無いことそのものではない★。
        #   いまは材料を常に同じ形で持つので、★採用が1件も無いこと★で見る。
        _m1 = g["material"]
        t("★★材料は、読み取り器に届かなくても同じ形で返る★★"
          "（★「無い」にすると、2AIの確定値を合流させる前に打ち切られる★）",
          isinstance(_m1, dict) and "adopted" in _m1)
        # ★★名鑑が1件しか無くても、止まらずに読みに行く★★
        #   （2026-09-15・運営者の指示）
        #   ＞ 機械的なところで止まっているものは止まらずに2AIに回すように。
        #   ★直す前は「集めに行かない」ことを試験していた★＝
        #     その近道のせいで、読める1件も読まず、2AIへの問いも作られず、
        #     ★2AIが確定させた値の合流（merge_into）にも届かなかった★。
        #   ★呼ばれた回数で見る★＝採用が0件かどうかで見ると、
        #     全部読みに行って独立2票に届かなかった場合と見分けられない。
        _calls = {"n": 0}

        def _count_read(u, n, **k):
            _calls["n"] += 1
            return {"url": u, "host": u.split("/")[2], "ok": True,
                    "reason": "OK",
                    "fields": {"payout_rate": {"1": "97.3%"}}}

        def _count_read_off(u, n, **k):
            _calls["n"] += 1
            return {"url": u, "host": u.split("/")[2], "ok": False,
                    "reason": "この試験では読みません"}

        _keep_reads = (_sl.read_page, _cl.read_page,
                       _at.read_page, _cz.read_page)
        _sl.read_page = _count_read
        _cl.read_page = _at.read_page = _cz.read_page = _count_read_off
        try:
            g2 = gather("L試験機")
        finally:
            (_sl.read_page, _cl.read_page,
             _at.read_page, _cz.read_page) = _keep_reads
        t("★★名鑑が1件だけでも、止まらずに読みに行く★★"
          "（★止まると、2AIが確定させた値を合流させる所まで届かない★）",
          _calls["n"] > 0 and any("2件以上" in p for p in g2["problems"]))
        t("　★それでも1票しかない値は採用しない★"
          "（独立2出典の決まりは、この近道ではなく票の数え方が守っている）",
          not usable_material(g2["material"]))

        # ★★減って1件になる道も、全部そのまま進む★★
        #   （2026-09-15・Codexの指摘。台帳#674）
        #   ★入口だけ直しても意味がない★＝2件見つかったあとに
        #   「取れない」「メーカー欄が違う」「転載照合が失敗」で1件へ減る道が
        #   3本あり、そこにも同じ打ち切りがあった。
        #   ★3本とも、読み取り器が呼ばれるところまで進むことを見る★
        def _two_found(n, c=None):
            return {"results": {
                k: {"state": "FOUND", "url": f"https://{h}/1", "why": "",
                    "candidates": [], "surfaces": "1/1", "index_size": 9,
                    "problems": []}
                for k, h in (("a", "chonborista.com"), ("b", "nana-press.com"))}}

        def _gather_counting():
            _calls["n"] = 0
            _keep = (_sl.read_page, _cl.read_page, _at.read_page, _cz.read_page)
            _sl.read_page = _count_read
            _cl.read_page = _at.read_page = _cz.read_page = _count_read_off
            try:
                return gather("L試験機"), _calls["n"]
            finally:
                (_sl.read_page, _cl.read_page,
                 _at.read_page, _cz.read_page) = _keep

        _di.find = _two_found
        # ①取れないページがあって1件に減る道
        _keep_f674 = _fp.fetch

        def _fetch_one_bad(u, purpose="claim_material", get=None):
            if "nana-press" in u:
                raise _fp.PageError("この試験では取れません")
            return _keep_f674(u, purpose)

        _fp.fetch = _fetch_one_bad
        try:
            _g674a, _n674a = _gather_counting()
        finally:
            _fp.fetch = _keep_f674
        t("★★取れないページで1件に減っても、止まらずに読みに行く★★"
          "（★止まると、2AIへの問いも確定値の合流も届かない★）",
          _n674a > 0 and len(_g674a["urls"]) == 1)

        # ②メーカー欄の照合で1件に減る道
        _keep_lk674 = _mc.lookup

        def _lookup_one_bad(u, n, **k):
            if "nana-press" in u:
                return {"url": u, "identity_ok": False,
                        "reason": "NAME_CORE_MISMATCH"}
            return {"url": u, "identity_ok": True, "model_code": "L1",
                    "reason": "OK", **_MKC(k)}

        _mc.lookup = _lookup_one_bad
        try:
            _g674b, _n674b = _gather_counting()
        finally:
            _mc.lookup = _keep_lk674
        t("★★メーカー欄の照合で1件に減っても、止まらずに読みに行く★★",
          _n674b > 0 and len(_g674b["urls"]) == 1)

        # ③転載照合で取得できず1件に減る道
        _keep_lc674 = _lc.check
        _lc.check = lambda urls: {
            "suspects": [], "checked": [], "problems": [],
            "failed": [u for u in urls if "nana-press" in u]}
        try:
            _g674c, _n674c = _gather_counting()
        finally:
            _lc.check = _keep_lc674
        t("★★転載照合で取れずに1件へ減っても、止まらずに読みに行く★★",
          _n674c > 0 and len(_g674c["urls"]) == 1)

        # ★★同定は、材料を読むのと同じ本文で行う★★（2026-09-15・台帳#675）
        #   ★別々に取ると★＝観測した題やメーカー欄が、記事の材料になった
        #   本文と食い違いうる。控えを当てる条件に本文の指紋を使うので、
        #   ★ここが同じでないと、2AIが決めた控えが永久に効かない★。
        _seen_pages = {"n": 0, "bad": 0}
        _keep_lk675 = _mc.lookup

        def _lookup_watch(u, n, **k):
            _seen_pages["n"] += 1
            if k.get("page") is None:
                _seen_pages["bad"] += 1
            return {"url": u, "identity_ok": True, "model_code": "L1",
                    "reason": "OK", "reason_codes": [], "decision": "ACCEPT",
                    **_MKC(k)}

        _di.find = _two_found
        _mc.lookup = _lookup_watch
        try:
            _gather_counting()
        finally:
            _mc.lookup = _keep_lk675
        t("★★同定には、取ってきた本文をそのまま渡す★★"
          "（★渡さないと、分類した本文と材料にする本文が別物になる★）",
          _seen_pages["n"] == 2 and _seen_pages["bad"] == 0)

        # ★★符丁を「付ける側」も本物で通す★★（2026-09-15・CodexのP1）
        #   ★直す前★＝止まることの試験は `gather` ごと偽物にして、
        #   ★試験が自分で符丁を付けて★いた。＝本番から符丁を外しても緑。
        #   ＝いま塞いだのと同じ fail-open をもう一度作っていた（罠③）。
        #   ここでは★控えの読み込みを本当に例外にして、本物の gather を通す★。
        _keep_load674 = _mic.load

        def _load_broken():
            raise _mic.CacheError("この試験では控えを読めません")

        _mic.load = _load_broken
        try:
            _g674d, _ = _gather_counting()
        finally:
            _mic.load = _keep_load674
        t("★★メーカー照合の控えを読めないことは、符丁つきで返る★★"
          "（★符丁を付けないと、止める側が見つけられない★）",
          any(MAKER_CACHE_UNREADABLE in str(p)
              for p in _g674d["problems"]))

        # ★架空ホストは票に数えられない★（2026-08-09・登録されていない発行者は
        #   default deny にしたため、実在の発行者で試す）
        _di.find = lambda n, c=None: {"results": {
            k: {"state": "FOUND", "url": f"https://{h}/1", "why": "",
                "candidates": [], "surfaces": "1/1", "index_size": 9, "problems": []}
            for k, h in (("a", "chonborista.com"), ("b", "nana-press.com"))}}
        _mc.lookup = lambda u, n, **k: {"url": u, "identity_ok": True, "model_code": "L1", "reason": "OK", **_MKC(k)}
        _sl.read_page = lambda u, n, **k: {
            "url": u, "host": u.split("/")[2], "ok": True, "reason": "OK",
            "fields": {"payout_rate": {"1": "97.3%"}}}
        g2 = gather("L試験機")
        t("　2件そろえば型式名と材料を集める",
          g2["model_code"] == "L1" and g2["material"] is not None)

        # ★★名簿に無い言い回しの失敗でも、2AIへの問いになる★★
        #   （2026-09-10・CodexのP0）★直す前は「文言の名簿」頼りだった★ので、
        #   新しい失敗の言い回しは名簿に載るまで問いにならず、
        #   2機種が毎朝エラーも出さずに止まっていた。
        #   ★本番の `gather` を通す★＝作るだけで捨てていないことも見る。
        _di.find = lambda n, c=None: {"results": {
            k: {"state": "FOUND", "url": f"https://{h}/1", "why": "",
                "candidates": [], "surfaces": "1/1", "index_size": 9,
                "problems": []}
            for k, h in (("a", "chonborista.com"), ("b", "nana-press.com"))}}
        _keep_f_rq = _fp.fetch

        def _fetch_typed(u, purpose="claim_material", get=None):
            if "nana-press" in u:
                _e = _fp.PageError("ぜんぜん違う言い方の失敗です")
                _e.stage = _rf.STAGE_USER_AREA
                _e.failed_contract = "件数が1件以上なら投稿欄の一覧の箱がある"
                _e.observations = {"missing_boxes": "list-machinesreviews"}
                _e.url = u
                _e.raw = "<html>x</html>"
                raise _e
            return _keep_f_rq(u, purpose, get)

        _fp.fetch = _fetch_typed
        try:
            _grq = gather("L試験機")
        finally:
            _fp.fetch = _keep_f_rq
        _rqs = _grq.get("read_questions") or []
        t("★★名簿に無い言い回しの失敗でも、2AIへの問いになる★★"
          "（★繋がっていないと、新しい失敗のたびに名簿を足す羽目になる★）",
          bool(_rqs) and "USER_AREA" in _rqs[0]
          and "件数が1件以上なら投稿欄の一覧の箱がある" in _rqs[0]
          and "missing_boxes=list-machinesreviews" in _rqs[0])
        t("　（対照）型のついていない失敗は問いにしない",
          _rf.question_for(ValueError("ただの失敗")) == "")

        # ★★恩恵の分からない天井が、必ず2AIへの問いになる★★
        #   （2026-09-27・台帳#717・Codexの指摘3）
        #   ★黙って落とすと、回数は読めているのにその天井が永久に欠落する★。
        #   ★合流口まで通す★＝`ask_2ai` は後段で作り直されるので、
        #   `read_questions` に入れて `_deliver_read_questions` を通ることを見る。
        #   ★★材料は本物の読み取りから作る★★（2026-09-27・Codexの指摘）＝
        #   前に書いた試験は `sources` にURLらしい文字を**手で入れ**、
        #   問いの組み立ても**書き写して**いたので、本番だけが壊れても緑だった。
        _TH_Q = "▼CZスルー回数天井 CZでAT非当選が最大6回続くと天井到達。"
        _mb_pages = [{"ok": True, "host": h, "url": f"https://{h}/zz/1/",
                      "ceilings": _cl.from_sentences(_TH_Q)}
                     for h in ("chonborista.com", "nana-press.com")]
        _mb_rows = _cl.compare(_mb_pages).get("missing_benefit") or []
        _mb_got = {"material": {"ceilings": {
            "adopted": [], "need_third": [], "missing_benefit": _mb_rows}},
            "problems": []}
        _mb_got.setdefault("read_questions", []).extend(
            missing_benefit_questions(_mb_rows))
        _mb_out = {"ask_2ai": []}
        _deliver_read_questions(_mb_out, _mb_got)
        t("★★恩恵の分からない天井は、必ず2AIへの問いになる★★"
          "（★黙って落とすと、その天井が永久に欠落する★）",
          len(_mb_out["ask_2ai"]) == 1
          and "スルー天井（CZ）" in _mb_out["ask_2ai"][0]
          and "恩恵が読み取れていません" in _mb_out["ask_2ai"][0])
        t("★★問いには、2AIが実際に開けるURLが入る★★"
          "（★票の系列ID（lin-…）では、そのページに行けない★）",
          "https://chonborista.com/zz/1/" in _mb_out["ask_2ai"][0]
          and "lin-" not in _mb_out["ask_2ai"][0])
        t("★★問いの項目名は、その候補のためのもの★★"
          "（★`--field ceiling` 固定だと、2つ目の答えが1つ目と既存の記録を上書きする★）",
          "--field ceiling#through-cz-6" in _mb_out["ask_2ai"][0])
        # ★候補が2つあれば、項目名も2つに分かれる★
        _two = _cl.compare([
            {"ok": True, "host": h, "url": f"https://{h}/zz/2/",
             "ceilings": _cl.from_sentences(
                 _TH_Q
                 + "▼ボーナススルー回数天井"
                   " ボーナスでAT非当選が最大4回続くと天井到達。")}
            for h in ("chonborista.com", "nana-press.com")]).get(
                "missing_benefit") or []
        _qs2 = missing_benefit_questions(_two)
        t("★★候補が2つなら、記録の項目名も2つに分かれる★★"
          "（同じ名前だと、あとの答えが前の答えを消す）",
          len(_qs2) == 2
          and len({q.split("--field ", 1)[1].split(" ", 1)[0] for q in _qs2}) == 2)
        # ★★モードだけ違う2件は、問いの文でも見分けられる★★
        #   （2026-09-27・Codexの指摘）＝項目名だけ分けても、
        #   ★2AIには同じ文面が2つ並ぶだけ★で、どちらの話か決められない。
        _mb_mode = _cl.compare([
            {"ok": True, "host": h, "url": f"https://{h}/zz/4/", "ceilings": [
                _cl._atom("GAME", 999, "G", counted="通常時", benefit=""),
                _cl._atom("GAME", 999, "G", counted="通常時", benefit="",
                          mode="特殊モード")]}
            for h in ("chonborista.com", "nana-press.com")]).get(
                "missing_benefit") or []
        _qs_mode = missing_benefit_questions(_mb_mode)
        t("★★モードだけ違う2件は、問いの文でも見分けられる★★"
          "（★同じ文面が2つ並ぶと、2AIはどちらの話か決められない★）",
          len(_qs_mode) == 2
          and len(set(_qs_mode)) == 2
          and sum("モード＝特殊モード" in q for q in _qs_mode) == 1)
        # ★★案内に「値へ入れる項目」が並ぶ★★（2026-09-27・Codexの指摘）＝
        #   ★これが無いと、案内どおり記録した2件目が
        #   材料へ取り込むときに黙って捨てられる★（値が同一に見えるため）。
        t("★★案内が、記録する値に入れる項目を名指しする★★"
          "（★省くと2件目が取り込みで捨てられる★）",
          sum("mode=特殊モード" in q for q in _qs_mode) == 1
          and all("counted=通常時" in q and "kind=GAME" in q
                  for q in _qs_mode))
        # ★★設定変更後に短くなる天井は、朝一・リセットの記録へ案内する★★
        #   （2026-10-04・pw_10501 で実際に起きた）＝案内どおり `ceiling#…` に
        #   記録すると、天井・恩恵の欄に「設定変更後」と書かれない2本目の
        #   ゲーム数天井ができ、★監査36が書き込みを毎回取り消す★。
        #   サイトの作りでは、この天井は `reset#ceiling`（CEILING_SHORTENED）。
        _mb_rs = _cl.compare([
            {"ok": True, "host": h, "url": f"https://{h}/zz/5/", "ceilings": [
                _cl._atom("GAME", 600, "G", counted="通常時", benefit="",
                          after_event="設定変更")]}
            for h in ("chonborista.com", "nana-press.com")]).get(
                "missing_benefit") or []
        _qs_rs = missing_benefit_questions(_mb_rs)
        t("★★設定変更後に短くなる天井は reset# の記録へ案内する★★"
          "（★ceiling#… へ記録すると監査36が書き込みを毎回取り消す★）",
          len(_qs_rs) == 1
          and "--field reset#" in _qs_rs[0]
          and "kind=CEILING_SHORTENED" in _qs_rs[0]
          and "games=600" in _qs_rs[0]
          and "--field ceiling#" not in _qs_rs[0])
        # ★★設定変更後の天井が2つなら、記録の項目名も2つに分かれる★★
        #   （2026-10-04・Codexの指摘1）＝`reset#ceiling` 固定だと、
        #   ★あとの答えが前の記録を上書きする★。
        _mb_rs2 = _cl.compare([
            {"ok": True, "host": h, "url": f"https://{h}/zz/6/", "ceilings": [
                _cl._atom("GAME", 250, "G", counted="CZ間", benefit="",
                          after_event="設定変更"),
                _cl._atom("GAME", 600, "G", counted="AT間", benefit="",
                          after_event="設定変更")]}
            for h in ("chonborista.com", "nana-press.com")]).get(
                "missing_benefit") or []
        _qs_rs2 = missing_benefit_questions(_mb_rs2)
        t("★★設定変更後の天井が2つなら、reset# の項目名も2つに分かれる★★"
          "（★同じ名前だと、あとの答えが前の記録を上書きする★）",
          len(_qs_rs2) == 2
          and all("--field reset#" in q for q in _qs_rs2)
          and len({q.split("--field ", 1)[1].split(" ", 1)[0]
                   for q in _qs_rs2}) == 2)
        t("　（対照）設定変更と関係の無い天井は、今までどおり候補の項目名へ案内する",
          "--field ceiling#" in _qs_mode[0]
          and "reset#ceiling" not in _qs_mode[0])
        # ★★型式名の食い違いは、2AIが同じ機種と控えたときだけ通す★★（2026-12-03・ゼーガペインETR）
        import model_code_same as _mcs_t
        import tempfile as _tf_mcs
        _keep_mcs = _mcs_t.STORE
        try:
            _mcs_t.STORE = os.path.join(_tf_mcs.mkdtemp(prefix="mcs_amr_"), "model_code_same.json")
            _lk2 = [{"url": "https://p-town.dmm.com/machines/1", "model_code": "LテストETRND06G"},
                    {"url": "https://pachiseven.jp/machines/2", "model_code": "LテストETR"}]
            t("★★型式名が食い違っていて控えが無ければ止めたまま★★",
              model_code_conflict_waived("zzz_mc", _lk2) is False)
            _mcs_t.record({"slug": "zzz_mc", "pages": [
                               {"url": "https://p-town.dmm.com/machines/1", "code": "LテストETRND06G"},
                               {"url": "https://pachiseven.jp/machines/2", "code": "LテストETR"}],
                           "by": ["claude", "codex"], "why": "機種名・導入日・機械割が一致し同じ機種（試験）"})
            t("★★2AIが同じ機種と控えた食い違いは止めない★★（ゼーガペインETR・2026-12-03）",
              model_code_conflict_waived("zzz_mc", _lk2) is True)
            t("★★控えに無い型式名が増えたら止める★★",
              model_code_conflict_waived("zzz_mc", _lk2 + [{"url": "https://nana-press.com/x",
                                                             "model_code": "LべつETR"}]) is False)
            t("★★同じ略記のページが差し替わったら止める★★（Codex review_mcs の2）",
              model_code_conflict_waived("zzz_mc", [_lk2[0], dict(_lk2[1], url="https://pachiseven.jp/machines/9")])
              is False)
            t("　別の機種の控えでは通さない", model_code_conflict_waived("zzz_mc2", _lk2) is False)
            with open(_mcs_t.STORE, "w", encoding="utf-8") as _f_mc:
                _f_mc.write("{壊れた")
            t("　控えが読めなければ止めたまま", model_code_conflict_waived("zzz_mc", _lk2) is False)
        finally:
            _mcs_t.STORE = _keep_mcs
        # ★★2AIがもう答えた候補は問いにしない★★（2026-10-29・記録済み／読み違いと控え済み）
        _keep_fs = _cv.for_slug_checked
        import ceiling_dismiss as _cd_t
        _keep_df = _cd_t.dismissed
        try:
            _f_rs = [benefit_target_field(x) for x in _mb_rs2]
            _cv.for_slug_checked = lambda s: {_f_rs[0]: {}}
            _cd_t.dismissed = lambda s: {"ceiling#x": {"https://a.invalid/1"}}
            _nine = {"jp": "スルー天井", "amount": 9, "unit": "スルー", "field": "ceiling#x",
                     "urls": ["https://a.invalid/1"]}
            _left = unanswered_benefit_rows("zzz_q", _mb_rs2 + [_nine])
            t("★★記録済み・読み違いと控え済みの候補は問いにしない★★（毎朝同じ問いが出ていた・2026-10-29）",
              [benefit_target_field(x) for x in _left] == _f_rs[1:]
              and len(missing_benefit_questions(_left)) == 1)
            _old9 = dict(_nine, field="ceiling#new-1", old_fields=["ceiling#old-1"])
            _cv.for_slug_checked = lambda s: {"ceiling#old-1": {}}
            t("★★前の版の項目名で記録済みなら、新しい名前でも答え済みと見る★★（Codex review378 の1）",
              unanswered_benefit_rows("zzz_q", [_old9]) == [])
            _old9b = dict(_nine, field="ceiling#new-2", old_fields=["ceiling#old-1"])
            t("★★前の名前を2つの問いが共有していれば、どちらも答え済みと見ない★★（review379 の1）",
              len(unanswered_benefit_rows("zzz_q", [_old9, _old9b])) == 2)
            _plain9 = dict(_nine, field="ceiling#old-1")
            t("★★前の名前がほかの問いの今の名前なら、それで答え済みと見ない★★（review380 の1）",
              [x.get("field") for x in unanswered_benefit_rows("zzz_q", [_plain9, _old9])] == ["ceiling#new-1"])
            _cv.for_slug_checked = lambda s: {}
            _cd_t.dismissed = lambda s: {"ceiling#x": {"https://a.invalid/1"}, "ceiling#old-1": {"https://a.invalid/1"}}
            t("★★共有する前の名前の読み違いの控えは、読んだ先が収まれば両方の問いに効く★★（review411 の2）",
              unanswered_benefit_rows("zzz_q", [_old9, _old9b]) == []
              and len(unanswered_benefit_rows("zzz_q", [dict(_old9b, urls=["https://b.invalid/2"])])) == 1)
            _cd_t.dismissed = lambda s: {"ceiling#x": {"https://a.invalid/1"}}
            _cv.for_slug_checked = lambda s: {_f_rs[0]: {}}
            t("★★読んだ先が控えと違えば（新しい出典に載った）問いを戻す★★（Codex review efdd1f8f の1）",
              len(unanswered_benefit_rows("zzz_q", [dict(_nine, urls=["https://b.invalid/2"])])) == 1
              and len(unanswered_benefit_rows("zzz_q", [dict(_nine, urls=[])])) == 1)

            def _boom(s):
                raise ValueError("壊れた控え")
            _cv.for_slug_checked = _boom
            t("　確定値の控えだけが読めなくても、1件も外さない（Codex review efdd1f8f の3）",
              len(unanswered_benefit_rows("zzz_q", _mb_rs2 + [_nine])) == 3)
            _cv.for_slug_checked = lambda s: {_f_rs[0]: {}}
            _cd_t.dismissed = _boom
            t("　読み違いの控えだけが読めなくても、1件も外さない",
              len(unanswered_benefit_rows("zzz_q", _mb_rs2 + [_nine])) == 3)
        finally:
            _cv.for_slug_checked, _cd_t.dismissed = _keep_fs, _keep_df
        t("　URLが控えられていないときは、問いにそう書く（黙ってURL無しにしない）",
          "控えられていません" in missing_benefit_questions(
              [{"jp": "スルー天井", "amount": 6, "unit": "スルー",
                "counted": "CZ", "urls": [], "field": "ceiling#x"}])[0])
        # ★本番の入口が、この列を読んでいること★（罠③＝読み忘れを止める綱）
        #   ★字の並びで見ない★＝どちらが先に書かれているかは書き方しだいなので、
        #   ★同じ1文の中で `missing_benefit` を読み、問いを作り、
        #     `read_questions` へ入れていること★を木で見る。
        import ast as _ast_mb
        import inspect as _ins_mb
        def _mb_has(node):
            return any(
                isinstance(n, _ast_mb.Call)
                and getattr(n.func, "id", "") == "missing_benefit_questions"
                for n in _ast_mb.walk(node))

        # ★★いちばん内側の1文だけを見る★★＝包み（def や try）も文なので、
        #   そのまま数えると `gather` のどこかに `read_questions` があるだけで
        #   通ってしまい、★問いの行き先を別の入れ物へ変えても緑になる★。
        _mb_all = [s for s in _ast_mb.walk(
            _ast_mb.parse(_ins_mb.getsource(gather)))
            if isinstance(s, _ast_mb.stmt) and _mb_has(s)]
        _mb_stmts = [s for s in _mb_all
                     if not any(o is not s and _mb_has(o)
                                for o in _ast_mb.walk(s)
                                if isinstance(o, _ast_mb.stmt))]
        _mb_wired = [s for s in _mb_stmts
                     if "missing_benefit" in _ast_mb.dump(s)
                     and "read_questions" in _ast_mb.dump(s)]
        t("★★材料を集める側が missing_benefit を読んで問いにしている★★"
          "（読まないと、落とした天井が誰にも届かない）",
          bool(_mb_stmts) and bool(_mb_wired))

        # ★★3件見つかって1件取れないとき、通しで確かめる★★
        #   （2026-09-08・Codexの指摘）
        #   ★取れなかったページは、数える前に一覧から外れている★ので、
        #   「残った2件」だけを見て「読む先（全部）」と書いていた。
        #   ★名鑑は実際に3件ある★（ちょんぼりすた・なな徹・DMM）ので、
        #   1件落ちても2件残り、件数の関門も通る＝本番で起きうる形。
        #   ★試験が自分で数えない★＝本番の gather が返した値だけを見る。
        _u3 = {"a": "https://chonborista.com/slot/l-test/1/",
               "b": "https://nana-press.com/kaiseki/machine/9999/",
               "c": "https://p-town.dmm.com/machines/9999/"}
        _di.find = lambda n, c=None: {"results": {
            k: {"state": "FOUND", "url": v, "why": "", "candidates": [],
                "surfaces": "1/1", "index_size": 9, "problems": []}
            for k, v in _u3.items()}}
        _keep_fetch3 = _fp.fetch

        def _fetch_but_one(u, purpose="claim_material", get=None):
            if u == _u3["c"]:
                raise _fp.PageError("試験：このページは取れません")
            return _keep_fetch3(u, purpose, get)

        _fp.fetch = _fetch_but_one
        try:
            g3 = gather("L試験機")
        finally:
            _fp.fetch = _keep_fetch3
        t("★★出典が1件取れなかったら『全部そろった』とは言わない★★"
          "（★取れなかったページは数える前に一覧から外れていた★）",
          g3.get("all_urls_complete") is False and len(g3["urls"]) == 2)
        # ★問いの側にも出る★（本番と同じ渡し方をする。
        #   ★complete は gather が返した値をそのまま使う★＝試験は計算しない）
        _q3 = _ba.unresolved_questions(
            g3["problems"], g3.get("all_urls") or g3["urls"],
            complete=bool(g3.get("all_urls_complete")))
        t("　そのときの問いは「読む先（全部）」とは書かない",
          _q3 and "読む先（全部）" not in _q3[0]
          # ★汎用の文言だけでは足りない★（2026-09-08・Codexの指摘）
          #   「全部ではありません」は complete=False なら必ず出るので、
          #   ★合図を壊しても通ってしまう★。理由まで見る。
          and "取れなかった出典があります" in _q3[0])
        # ★（対照）3件とも取れたら「全部」と言う★
        g3b = gather("L試験機")
        t("　（対照）3件とも取れたら「全部そろった」と言う",
          g3b.get("all_urls_complete") is True and len(g3b["urls"]) == 3)
        # ★★メーカー欄の不一致で外したページは「読めていない」に数えない★★
        #   （2026-09-08・Codexの指摘3）
        #   ★正しい除外まで「全部ではありません」にすると、
        #     そういう機種は永久に読み終わらないことになる★
        _keep_lookup3 = _mc.lookup
        _mc.lookup = lambda u, n, **k: {
            "url": u, "identity_ok": True, "model_code": "L1", "reason": "OK",
            "maker_check": ({"state": "MISMATCH", "seen": "別の会社",
                             "expected": "heiwa", "owners": ["x"]}
                            if u == _u3["c"] else
                            {"state": "MATCH", "seen": "平和",
                             "expected": "heiwa", "owners": ["heiwa"]})}
        try:
            g3c = gather("L試験機", "heiwa", slug="dmm_9999",
                         machine_name="L試験機", release_date="2026-10-05")
        finally:
            _mc.lookup = _keep_lookup3
        # ★★メーカー欄が違うだけでは外さない★★（2026-09-17・運営者の指示）
        #   ★直す前★＝別の社と読めたら黙って外していた。
        #   ＝DMM「アデリオン」／名鑑「エンターライズ」というだけで
        #   中身を持つ唯一のページが捨てられ、モンハンライズが8晩止まった。
        # ★★メーカー欄が違うページは、2AIへ回す★★（2026-09-17）
        #   ★拒否はしない★＝会社の表記が違うことは別機種である理由に
        #   ならない（それで8晩止めた）。★黙って採用もしない★＝
        #   機械が食い違いを観測しているので、2AIに読んでもらう。
        t("★★メーカー欄が違うページは、材料にせず2AIへ回す★★"
          "（★拒否もしない／黙って採用もしない★／"
          "★まだ決まっていないので「全部読めた」とは言わない★）",
          g3c.get("all_urls_complete") is False and len(g3c["urls"]) == 2)
        # ★★一覧そのものを読めなかった名鑑も「読めていない」★★
        #   （2026-09-08・Codexの指摘）
        #   ★票がそろうと記録から消えていた★ので、
        #   「2件は読めた、3件目は一覧が壊れていた」でも「全部」と言っていた。
        def _find_with(state):
            return lambda n, c=None: {"results": dict(
                {k: {"state": "FOUND", "url": _u3[k], "why": "",
                     "candidates": [], "surfaces": "1/1", "index_size": 9,
                     "problems": []} for k in ("a", "b")},
                c9={"state": state, "url": None, "why": "試験", "candidates": [],
                    "surfaces": "0/1", "index_size": 0, "problems": []})}

        _di.find = _find_with("CATALOG_UNHEALTHY")
        g4 = gather("L試験機")
        t("★★名鑑の一覧を読めなかったら『全部そろった』とは言わない★★"
          "（★票がそろうと、この記録は消えていた★）",
          g4.get("all_urls_complete") is False)
        _di.find = _find_with("AMBIGUOUS_CANDIDATES")
        t("　候補を決められなかった名鑑も同じ",
          gather("L試験機").get("all_urls_complete") is False)
        _di.find = _find_with("HEALTHY_NO_MATCH")
        t("　（対照）一覧は読めて『載っていない』と確かめられたなら「全部」",
          gather("L試験機").get("all_urls_complete") is True)

        # ★★同じ名前の昔の機種があっても、自分のDMMのページは読む★★（2026-12-28）
        #   ★実例★＝dmm_5101（ツインエンジェル2・2026年）と、DMMの一覧に残る
        #   2008年の同名機種（番号312）。候補が2件になり、確かめ済みの自分の
        #   ページまで毎朝「候補を決められない」で外れていた。
        _own = "https://p-town.dmm.com/machines/9999"
        _old = "https://p-town.dmm.com/machines/312"

        def _find_same_name(cands, where):
            def _f(n, c=None):
                r = _find_with("AMBIGUOUS_CANDIDATES")(n)
                v = r["results"].pop("c9")
                v.update(candidates=list(cands), surfaces="1/1", index_size=9)
                r["results"][where] = v
                return r
            return _f

        def _urls_for(cands, slug, where="dmm-ptown"):
            _di.find = _find_same_name(cands, where)
            g = gather("L試験機", slug=slug)
            return list(g.get("urls") or []), set(g.get("unread") or ())

        _ow, _on = _urls_for([_own, _old], "dmm_9999")
        t("★★同じ名前の昔の機種が一覧にあっても、自分のDMMのページを読む★★",
          _own in _ow and _old not in _ow and "dmm-ptown" not in _on)
        _ow2, _on2 = _urls_for([_own, _old], "dmm_8888")
        t("★候補に自分の番号が無ければ、今までどおり選ばない★",
          _own not in _ow2 and _old not in _ow2 and "dmm-ptown" in _on2)
        _ow3, _on3 = _urls_for([_own, _old], "")
        t("　機種を名乗らなければ選ばない",
          _own not in _ow3 and _old not in _ow3 and "dmm-ptown" in _on3)
        _na = ["https://nana-press.com/kaiseki/machine/9999999/",
               "https://nana-press.com/kaiseki/machine/312/"]
        _ow4, _on4 = _urls_for(_na, "dmm_9999999", "nana-press")
        t("★ほかの名鑑の番号がたまたま同じでも選ばない★",
          not set(_na) & set(_ow4) and "nana-press" in _on4)
        # ★Codexの指摘★＝ほかの名鑑の一覧に自分のDMMのリンクが混じっていても、
        #   その名鑑を「読めた」ことにしない（読めていないのに「全部」と言わない）
        _ow5, _on5 = _urls_for(["https://pachiseven.jp/machines/99", _own],
                               "dmm_9999", "pachiseven")
        t("★ほかの名鑑の候補に自分のDMMのページが混じっていても、その名鑑は読めたことにしない★",
          _own not in _ow5 and "pachiseven" in _on5)

        # ★★メーカー欄を確かめられない除外は「読めていない」★★
        #   （2026-09-08・Codexの指摘）★MISMATCH だけが確定した除外★
        _di.find = lambda n, c=None: {"results": {
            k: {"state": "FOUND", "url": v, "why": "", "candidates": [],
                "surfaces": "1/1", "index_size": 9, "problems": []}
            for k, v in _u3.items()}}
        _keep_lookup4 = _mc.lookup

        def _with_state(st):
            _mc.lookup = lambda u, n, **k: {
                "url": u, "identity_ok": True, "model_code": "L1",
                "reason": "OK",
                "maker_check": ({"state": st, "seen": "別の会社",
                                 "expected": "heiwa", "owners": ["x"]}
                                if u == _u3["c"] else
                                {"state": "MATCH", "seen": "平和",
                                 "expected": "heiwa", "owners": ["heiwa"]})}
            return gather("L試験機", "heiwa", slug="dmm_9999",
                          machine_name="L試験機", release_date="2026-10-05")

        try:
            t("★★どの社か分からないページは、2AIが決めるまで未確認★★"
              "（★黙って外すのではなく、決まっていないと言う★）",
              _with_state("UNKNOWN").get("all_urls_complete") is False)
        finally:
            _mc.lookup = _keep_lookup4

        # ★★2件を下回って早く終わるときも、読めなかったことを残す★★
        #   （2026-09-08・Codexの指摘）★直す前は判定も問いも作られなかった★
        _keep_fetch5 = _fp.fetch

        def _fetch_two_fail(u, purpose="claim_material", get=None):
            if u in (_u3["b"], _u3["c"]):
                raise _fp.PageError("試験：このページは取れません")
            return _keep_fetch5(u, purpose, get)

        _fp.fetch = _fetch_two_fail
        try:
            g5 = gather("L試験機")
        finally:
            _fp.fetch = _keep_fetch5
        t("★★2件を下回って早く終わるときも、読めなかったことを残す★★"
          "（★いちばん読めていない機種で、問いが1つも作られなかった★）",
          g5.get("all_urls_complete") is False
          and any("読めなかった出典があります" in p for p in g5["problems"])
          and _ba.unresolved_questions(
              g5["problems"], g5.get("urls") or [],
              complete=bool(g5.get("all_urls_complete"))))

        _di.find = lambda n, c=None: {"results": {
            k: {"state": "FOUND", "url": f"https://{h}/1", "why": "",
                "candidates": [], "surfaces": "1/1", "index_size": 9,
                "problems": []}
            for k, h in (("a", "chonborista.com"), ("b", "nana-press.com"))}}

        # ★★★gather() を通して採否を確かめる★★★
        #   （2026-08-17・Codex依頼229。判定関数だけの試験では、
        #     「状態ではなく理由の文で決めている」という隣の契約の壊れ方を
        #     検知できなかった。★理由の文をわざと本番と違う言い回しにして★
        #     採否が状態で決まっていることを見る）
        _real_vf = _mic.verdict_for

        def _g_urls(state, cached=None, identity_ok=True):
            _mc.lookup = lambda u, n, **k: {
                "url": u, "identity_ok": identity_ok, "model_code": "L1",
                "reason": "（この文言は採否に関係しません）",
                "maker_check": {"state": state, "seen": "平和",
                                "expected": "olympia_estate",
                                "owners": ["heiwa"]}}
            _mic.verdict_for = lambda *a, **k: cached
            try:
                return len(gather("L試験機", "olympia_estate", slug="dmm_5086",
                                  machine_name="L試験機",
                                  release_date="2026-10-05")["urls"])
            finally:
                _mic.verdict_for = _real_vf

        t("★★機械が見て何も落ちていないページは、そのまま残る★★"
          "（★題に正式名が入っている、というだけの観測＝判断ではない★）",
          _g_urls("MATCH") == 2)
        # ★★メーカー欄は採否を決めない★★（2026-09-17・運営者の指示）
        #   ★直す前★＝メーカー欄を MATCH/RELATED/UNKNOWN/MISMATCH に分け、
        #   UNKNOWN と MISMATCH は★2AIに聞かずに黙って外して★いた。
        #   ＝DMM「アデリオン」／名鑑「エンターライズ」というだけで
        #   中身を持つ唯一のページが捨てられ、モンハンライズが8晩止まった。
        #   ★会社の表記が違うことは、そのページが別機種である理由にならない★。
        t("★★どの社か分からないページは、2AIが決めるまで使わない★★"
          "（★拒否ではない＝控えで『使う』と決まれば使う★）",
          _g_urls("UNKNOWN") == 0
          and _g_urls("UNKNOWN", cached="ACCEPT_MATERIAL") == 2)
        t("★★メーカー欄が別の社でも、拒否はしない★★"
          "（★これでモンハンライズが8晩止まっていた＝2AIが決めれば使える★）",
          _g_urls("MISMATCH", cached="ACCEPT_MATERIAL") == 2)
        t("　関係のある社も、2AIが決めれば使える",
          _g_urls("RELATED", cached="ACCEPT_MATERIAL") == 2
          and _g_urls("RELATED", cached=None) == 0)
        t("★★控えで『使わない』と決めてあれば外れる★★"
          "（★2AIが決めた除外は、見え方が変わっても消えない★）",
          _g_urls("RELATED", cached="REJECT_MATERIAL") == 0)
        t("　どの社に見えても、控えの『使わない』は効く",
          _g_urls("UNKNOWN", cached="REJECT_MATERIAL") == 0
          and _g_urls("MATCH", cached="REJECT_MATERIAL") == 0)
        # ★★同定に落ちたページは、2AIが決めるまで使わない★★
        t("★★機械が何か見つけたページは、2AIが決めるまで使わない★★",
          _g_urls("MATCH", identity_ok=False) == 0)
        t("　（対照）2AIが「使う」と決めてあれば使う",
          _g_urls("MATCH", identity_ok=False,
                  cached="ACCEPT_MATERIAL") == 2)
        # ★★「使わない」と「まだ確かめていない」を分ける★★
        #   （2026-09-08・Codexの指摘）
        #   ★直す前★＝控えの「使わない」を記録していなかったので、
        #   2AIが決着させた機種が、いつまでも
        #   「読む先は全部ではありません」と言われ続けた。
        _rescue = [{"url": "https://chonborista.com/slot/l-test/1/",
                    "identity_ok": False, "reason": "NAME_CORE_MISMATCH",
                    "name_in_body": True, "observed_maker": "平和"}]
        _dec_rej = maker_material_decision(
            _rescue, "dmm_9999", "heiwa",
            verdict_of=lambda *a, **k: "REJECT_MATERIAL",
            machine_name="L試験機", release_date="2026-10-05")
        t("★★2AIが「使わない」と決めたら、確かめられていない側に入れない★★"
          "（★確かめられていない扱いだと、決着した機種が永久に解けない★）",
          _rescue[0]["url"] in _dec_rej["bad"]
          and _rescue[0]["url"] in _dec_rej["rejected_by_cache"]
          and _rescue[0]["url"] not in (_dec_rej.get("unconfirmed") or set()))
        _dec_ask = maker_material_decision(
            _rescue, "dmm_9999", "heiwa", verdict_of=lambda *a, **k: None,
            machine_name="L試験機", release_date="2026-10-05")
        t("　（対照）まだ決めていなければ、確かめられていない側に入る",
          _rescue[0]["url"] in (_dec_ask.get("unconfirmed") or set())
          and _dec_ask["questions"])
        t("★★問いは、機械の見立てを「手がかり」として渡す★★"
          "（★判断として渡すと、2AIがそれに引っ張られる★）",
          "手がかり" in str(_dec_ask["questions"][0]["text"]))

        # ★★★2026-08-17・Codex依頼231の指摘1★★★
        #   材料の一覧（urls）だけ削って、型式名と登場年月を数える looks を
        #   削っていなかった。★正常2件＋外した1件★を混ぜて、
        #   外したページの型式名が採用されないところまで見る。
        def _g_mixed():
            _di.find = lambda n, c=None: {"results": {
                k: {"state": "FOUND", "url": f"https://{h}/1", "why": "",
                    "candidates": [], "surfaces": "1/1", "index_size": 9,
                    "problems": []}
                for k, h in (("a", "chonborista.com"), ("b", "nana-press.com"),
                             ("c", "p-town.dmm.com"))}}
            # 3件目（DMM）だけ、メーカー欄の表記が違い、控えで
            # 「使わない」と決めてあることにする。
            # ★MATCH 側は対象URLを渡さない呼び方★（通信しないため）なので、
            #   控えは (機種・期待する社・表記) で引かれる。表記で分ける。
            # ★型式名を持つのは、外すページだけにする★
            #   （両方が持っていると、正常な2票で採用されてしまい、
            #     消し漏らしがあっても試験が通ってしまう）
            _mc.lookup = lambda u, n, **k: {
                "url": u, "identity_ok": True, "reason": "OK",
                "model_code": "L9" if "p-town" in u else None,
                "release_hint": "2029-12" if "p-town" in u else "2026-11",
                "maker_check": {
                    "state": "MATCH",
                    "seen": "べつ表記" if "p-town" in u else "平和",
                    "expected": "olympia_estate", "owners": ["heiwa"]}}
            # ★対象ページで引く★（2026-09-17・v4＝鍵は機種と対象ページ）
            _mic.verdict_for = (
                lambda slug, st=None, fe=None, material_url="", **k:
                "REJECT_MATERIAL" if "p-town" in str(material_url)
                else None)
            try:
                return gather("L試験機", "olympia_estate", slug="dmm_5086",
                              machine_name="L試験機",
                              release_date="2026-10-05")
            finally:
                _mic.verdict_for = _real_vf

        _gm = _g_mixed()
        t("★★★控えで『使わない』と決めたページは、型式名の票からも外れる★★★"
          "（前は材料からだけ外れ、型式名は独立票に残って公開物へ出得た）",
          _gm["model_code"] is None
          and not _gm.get("observed_model_code")
          and all("p-town.dmm.com" not in u
                  for u in (_gm.get("observed_model_hosts") or []))
          and all("p-town.dmm.com" not in u for u in _gm["urls"]))
        t("　（対照）正常な2件はそのまま残る", len(_gm["urls"]) == 2)

        # ★★★2026-08-17・Codex依頼232の指摘★★★
        #   控えを読めないと「使わないと決めたページ」があるかも分からない。
        #   ★前は MATCH のページがそのまま材料にも票にも残っていた★
        #   （コメントには fail-closed と書いてあった）。
        _dec_ng = maker_material_decision(
            [{"url": "https://chonborista.com/1", "identity_ok": True,
              "reason": "OK",
              "maker_check": {"state": "MATCH", "seen": "平和",
                              "expected": "olympia_estate",
                              "owners": ["heiwa"]}}],
            "dmm_5086", "olympia_estate", cache=None, cache_ok=False)
        t("★★★控えを読めないときは、どのページも材料に使わない★★★"
          "（読めない＝『使わないと決めた分』が分からない・fail-closed）",
          _dec_ng["bad"] == {"https://chonborista.com/1"}
          and _dec_ng["accepted"] == set()
          and _dec_ng.get("cache_unreadable") is True)

        # ★★★題が略称のときの経路★★★（2026-09-17・運営者の指示）
        #   ＞ もうさ、機械的に見るのやめたら？
        #   ★機械は観測を渡すだけ★＝救えるかどうかを機械が決めない。
        _TU = "https://chonborista.com/slot/orinpia-slot/264134/"

        def _title_dec(cached=None, name_in_body=True, url=_TU,
                       observed_maker="京楽", expected="kyoraku",
                       identity_ok=False):
            looks = [{"url": url, "identity_ok": identity_ok,
                      "reason": "NAME_CORE_MISMATCH",
                      "name_in_body": name_in_body,
                      "observed_maker": observed_maker}]
            return maker_material_decision(
                looks, "dmm_5073", expected,
                verdict_of=lambda *a, **k: cached,
                machine_name="L試験機", release_date="2026-11-02")

        t("★★題が略称で落ちたページは、2AIが決めれば材料に戻る★★",
          _TU in _title_dec(cached="ACCEPT_MATERIAL")["accepted"])
        t("★★控えが無ければ材料に使わず、2AIへ問いを出す★★"
          "（★機械が『本文に正式名があるから本人だ』とは決めない★）",
          _title_dec()["accepted"] == set()
          and len(_title_dec()["questions"]) == 1
          and _TU in _title_dec()["bad"])
        # ★★足切り（本文にDMMの正式名が完全一致）は外した★★
        #   （2026-09-15・台帳#675／運営者の指示）
        #   ★実測でこれが効いていた★＝ちょんぼりすたのモンハンライズは
        #   コロンが半角なだけで完全一致が外れ、★黙って消えていた★。
        t("★★本文にDMMの正式名が完全一致でなくても、2AIへ回す★★"
          "（★コロンの全角・半角だけで機種が消えていた★）",
          len(_title_dec(name_in_body=False)["questions"]) == 1)
        t("　その事実は問いに書いてある（2AIが読んで判断できる）",
          "完全一致ではありません"
          in _title_dec(name_in_body=False)["questions"][0]["text"])
        t("　控えで『使わない』と決めてあれば、問いも出さない",
          _title_dec(cached="REJECT_MATERIAL")["questions"] == []
          and _title_dec(cached="REJECT_MATERIAL")["accepted"] == set())
        # ★★メーカー欄が読めないページも2AIへ回す★★
        #   ★直す前★＝読めない＝この型の前提が確かめられない、として
        #   黙って外していた。実測（ちょんぼりすたのモンハンライズ）では
        #   ★2AIに何も聞かれないまま毎晩消えていた★。
        t("★★メーカー欄が読めないページも2AIへ回す★★"
          "（★聞かないと、その機種は永久に止まる★）",
          len(_title_dec(observed_maker="")["questions"]) == 1
          and _title_dec(observed_maker="")["accepted"] == set())
        # ★★派生機・規格違いも2AIへ回す★★（2026-09-17）
        #   ★直す前★＝機械が「硬い落ち方」と決めて門前払いしていた。
        #   ★続編かどうかも本文を読まないと分からない★ので2AIが決める。
        t("★★派生機に見えるページも、2AIへ回す★★"
          "（★機械が門前払いを決めない＝落ち方の名簿を持たない★）",
          len(_title_dec()["questions"]) == 1)

        # --- ★★控えを作る → 採否 → 4つの読取器★★（一続きで試す） --------
        #   ★偽の控えを手で置かない★（罠①＝自分で作った材料を採点する）
        #   ★本物の略称の題を使う★（普通の題で試すと関門を通らない）
        _MN2 = "L転生王女と天才令嬢の魔法革命"
        _NICK2 = ("<title>【ガンゲイル(スマスロ)】解析情報まとめ 天井</title>"
                  '<a class="rating-btn">みんなの評価 (平均0)</a>'
                  '<div id="hyouka">星</div>'
                  '<ul class="commentlist"><li>投稿</li></ul>'
                  f'<div id="entry"><div>機種名 {_MN2}</div>'
                  "<div>メーカー 京楽</div>"
                  "<div>導入日 2026年10月5日</div></div>")
        _TU2 = "https://chonborista.com/slot/orinpia-slot/264134/"

        def _f2(u):
            _nw.LAST_FINAL_URL["url"] = u
            return _NICK2

        _pg2 = _fp.FetchedPage(_TU2, _TU2, _NICK2)
        _st2 = _mic._empty()
        _made2 = True
        try:
            _w2ai = "2AIで別々に本文を読み、同じ機種のページだと一致しました"
            _mic.remember(
                "dmm_5073",
                {"claude": {"verdict": "ACCEPT_MATERIAL", "why": _w2ai,
                            "body_sha256": _pg2.text_sha256},
                 "codex": {"verdict": "ACCEPT_MATERIAL", "why": _w2ai,
                           "body_sha256": _pg2.text_sha256}},
                [{"url": _TU2,
                  "quote": f"機種名 {_MN2} メーカー 京楽 導入日 2026年10月5日",
                  "kind": "directory_observation"}],
                "2026-09-17", target_url=_TU2, store=_st2, fetch=_f2,
                runtime_page=_pg2)
        except _mic.CacheError:
            _made2 = False
        t("★★題が略称のページでも、2AIが決めれば控えを作れる★★"
          "（★これで8晩止まっていた＝モンハンライズ★）", _made2)
        _v2 = _mic.verdict_for("dmm_5073", _st2, _f2, material_url=_TU2,
                               runtime_page=_pg2)
        t("★★作った控えが、採否で「材料に使う」になる★★",
          _v2 == "ACCEPT_MATERIAL")
        _dec2 = maker_material_decision(
            [{"url": _TU2, "identity_ok": False,
              "reason": "NAME_CORE_MISMATCH", "name_in_body": True,
              "observed_maker": "京楽"}],
            "dmm_5073", "kyoraku", cache=_st2, cache_ok=True,
            machine_name=_MN2, release_date="2026-10-05",
            pages={_TU2: _pg2})
        t("　その許可で、題が略称のページが材料に戻る（一続き）",
          _TU2 in _dec2["accepted"])
        _grant2 = grant_for(_dec2, {_TU2: _pg2})
        t("★★本番の許可証生成が、採否の結果から許可証を作る★★"
          "（手作りの許可証で試すと、ここを空に壊しても気づけない）",
          set(_grant2) == {_pg2.text_sha256})
        _keep_sl_read2 = _sl.read_page
        _sl.read_page = real_read
        try:
            _rd2 = {}
            for _mod, _nm in ((_sl, "基本スペック"), (_cl, "天井"),
                              (_cz, "CZ"), (_at, "AT仕様")):
                _rd2[_nm] = _mod.read_page(_TU2, _MN2, expected_maker="kyoraku",
                                           grant=_grant2, page=_pg2)
            _rd2_ng = _sl.read_page(_TU2, _MN2, expected_maker="kyoraku",
                                    grant=None, page=_pg2)
        finally:
            _sl.read_page = _keep_sl_read2
        t("★★4つの読取器が、その許可で通る★★"
          "（★直す前は材料側でもう一度断っていた＝2AIが決めても何も読めない★）",
          all(v.get("ok") for v in _rd2.values()))
        t("　（対照）許可証が無ければ、同じページは通らない",
          not _rd2_ng.get("ok"))

        real_cats = _nw.CATALOGS
        _nw.CATALOGS = os.path.join(_tmpdir, "cats.json")
        with open(_nw.CATALOGS, "w", encoding="utf-8") as _f:
            json.dump({"schema": "maker-catalogs/v1", "catalogs": {
                "m": {"name": "試験", "status": "ACTIVE",
                      "list_url": "https://m.example/products/slot/",
                      "link_prefix": "https://m.example/products/slot/"},
                # ★実在題の試験用（かぎ括弧の外の社名検査で使う）★
                "daito_test": {"name": "大都技研", "status": "ACTIVE",
                               "list_url": "https://d.example/slot/",
                               "link_prefix": "https://d.example/slot/"}}},
                _f, ensure_ascii=False)

        # -------- Codex16回目の反例（自分で再現してから直した）
        t("★★別会社のURLで記事を作れない★★"
          "（--maker は入力のままデータへ入っていた・Codex16回目）",
          any("場所ではありません" in x for x in _verify_maker(
              "https://other.example/x/", "m")))
        t("★★公式と違う登場年月では記事を作れない★★"
          "（いつ打てるかを誤って読者に出せた・Codex16回目）",
          any("公式と違います" in x for x in _verify_release(
              "<body>2026年9月 登場</body>", "2026-08")))
        t("　名簿に無いメーカーは通さない",
          any("名簿にありません" in x for x in _verify_maker("https://x/", "nosuch")))
        # ★★2026-09-18：公開を止める側から外した★★（運営者の方針＝既定は2AI）
        #   ★観測としては残す★＝2AIへの問いの材料になる。
        #   ★読者は材料側で守られる★＝そのページを材料に使うかは2AIが決め、
        #   答えが無ければその晩は使わない。
        t("　見張れていない社は、観測として残す（公開は止めない）",
          _verify_maker("https://evil.example/x/", "fujishoji") != []
          and _blocking(_verify_maker("https://evil.example/x/",
                                      "fujishoji")) == [])
        t("★★試験が残した公開途中の目印（zzz_）は、夜のタスクが掃除してから進む★★"
          "（残ると毎晩ここで止まり、新台が永久に公開されなかった・2026-10-02）",
          is_test_marker({"slug": "zzz_audit33", "selftest": True}) is True
          and is_test_marker({"slug": "zzz_audit33"}) is False
          and is_test_marker({"slug": "dmm_5104", "selftest": True}) is False
          and zzz_slug_allowed("dmm_5104") is True
          and zzz_slug_allowed("zzz_x") is True                     # ★いまは試験の最中★
          and (lambda k: (os.environ.pop(_pub.SELFTEST_MARK_ENV, None),
                          zzz_slug_allowed("zzz_x"),
                          os.environ.__setitem__(_pub.SELFTEST_MARK_ENV, "1"))[1])(0) is False
          and is_test_marker({}) is False and is_test_marker(None) is False
          and inspect.getsource(main).index("is_test_marker(left)")
          < inspect.getsource(main).index("    if left:\n        msg = "))
        t("★★ログに残せなかったら待ち行列から外さない★★"
          "（待ち行列にもどこにも無い機種＝黙って消える・Codex19回目）",
          "ログに残せなかったので" in inspect.getsource(give_up_now))
        t("★★コミットしたのに出せていないものを、次の実行で先に出す★★"
          "（未pushのコミットが後続を全部止める・Codex19回目）",
          "_mark_push_pending" in inspect.getsource(push_after_publish)
          and "retry_push_first" in inspect.getsource(main))
        t("★★公開が途中なら、書き込む日は進まない★★"
          "（進むと公開できる機種を待ち行列から捨てていた・Codex19回目）",
          "戻すまで進みません" in inspect.getsource(main))
        t("★★出せていないなら成功として返さない★★"
          "（手元に書いただけで成功にしていた・Codex19回目）",
          "push_ng" in inspect.getsource(main))
        t("★★やり直しはコミットからやらない★★"
          "（変更が無いので必ず失敗し、pushへ一度も届かなかった・Codex20回目）",
          "already_committed=True" in inspect.getsource(retry_push_first))
        t("★★出せていない公開の片付けを、どの経路より先にやる★★"
          "（直接指定の経路がその手前にあり、目印を上書きできた・Codex20回目）",
          inspect.getsource(main).index("retry_push_first")
          < inspect.getsource(main).index("if args.name:"))
        t("★★どこにも残せなかったURLは『見た』ことにしない★★"
          "（待ち行列にも台帳にも無いまま既知になると黙って消える・Codex20回目）",
          (lambda sn: (_forget(sn, "m", "https://x/1"),
                       sn["makers"]["m"]["urls"] == ["https://x/2"])[1])(
              {"makers": {"m": {"urls": ["https://x/1", "https://x/2"],
                                "count": 2}}}))
        t("★★gitの失敗メッセージから鍵を伏せる★★"
          "（push の失敗文にURLごと出て、画面・ログ・台帳へ入っていた）",
          "ghp_x" not in _hide("fatal: https://u:ghp_x@github.com/a/b.git")
          and "***@" in _hide("fatal: https://u:ghp_x@github.com/a/b.git"))
        t("★★1日の枠は公開部の中、最初の書き込み直前に使う★★"
          "（途中公開や監査で断られたときにも枠が消えていた・Codex20回目）",
          "before_write" in inspect.getsource(_pub._publish))
        t("　60日打ち切りも、ログに残せたときだけ外す",
          "待ち行列に戻しました" in inspect.getsource(main))
        t("★★型式名が『まだ載っていない』と『食い違う』を分ける★★"
          "（同じ扱いで、明日には載る新台を初回で捨てていた・Codex21回目）",
          retry_later(["型式名: 型式名がまだどの名鑑にも載っていません"])
          and not retry_later(["型式名: 型式名がまだどの名鑑にも載っていません",
                               "既に登録されている疑い"]))
        t("★★型式名の食い違いは待ち行列に残す★★（2AIが model_code_same で控えれば翌晩に進む・2026-12-03）",
          retry_later(["型式名: 名鑑ごとに型式名が食い違っています: {}"]))
        t("★★待ち行列は最後に試した日が古い順に回す★★"
          "（見つけた日だけで並べると6件目以降が一度も試されない・Codex21回目）",
          [x["identity_url"] for x in pick_work({"items": {
              "q_1": {"queue_id": "q_1", "state": "READY", "name": "a",
                      "identity_url": "https://x/a", "maker": "m",
                      "release": "2026-09", "first_seen": "2026-07-01",
                      "last_try": "2026-07-31", "tries": 1},
              "q_2": {"queue_id": "q_2", "state": "READY", "name": "b",
                      "identity_url": "https://x/b", "maker": "m",
                      "release": "2026-09", "first_seen": "2026-07-20",
                      "last_try": "2026-07-01", "tries": 1}}})]
          == ["https://x/b", "https://x/a"])
        t("★★書けた時点で必ず目印を残す★★"
          "（コミット前に止まると目印が無く、翌日なにも復旧できなかった・Codex21回目）",
          "WRITTEN" in inspect.getsource(run_one)
          and "WRITTEN" in inspect.getsource(retry_push_first))
        t("★★目印は公開部が『途中』を消す前に作る★★"
          "（あとから作ると、戻る間に止まったとき目印が無くなる・Codex22回目）",
          "on_written" in inspect.getsource(run_one)
          and "on_written" in inspect.getsource(_pub._publish))
        t("★★関所の呼び出しに文字コード指定がある★★"
          "（無いと関所が理由を印字した瞬間に落ち、本当の理由が失われた・2026-08-01実機）",
          "PYTHONIOENCODING" in inspect.getsource(push_after_publish))
        t("★★push目印は原子的に書く★★"
          "（途中で止まると壊れた目印が残り、全公開が恒久停止した・Codex23回目）",
          "write_atomic" in inspect.getsource(_mark_push_pending)
          and 'open(PUSH_PENDING, "w"' not in inspect.getsource(_mark_push_pending))
        t("★★push前に実リモートの先端と基準を突き合わせる★★"
          "（基準が古いと確かめていない範囲ごと出せた・Codex24回目）",
          "ls-remote" in inspect.getsource(push_after_publish))
        t("★★pushは「先端がそのままなら」の条件つき★★"
          "（ls-remoteとpushの隙間に巻き戻されると検査外まで出た・Codex25回目）",
          "--force-with-lease=refs/heads/" in inspect.getsource(push_after_publish)
          and "is-ancestor" in inspect.getsource(push_after_publish))
        t("★★下見は目印の片付け（コミット・push）をしない★★"
          "（見るだけの実行がロック無しで公開していた・Codex25回目）",
          "下見では触りません" in inspect.getsource(main)
          and inspect.getsource(main).index("if args.apply:")
          < inspect.getsource(main).index("retry_push_first()"))
        t("★★メーカー照合は転送先（最終URL）に対して行う★★"
          "（別の場所へ転送されても元のURLで照合していた・Codex26回目）",
          "LAST_FINAL_URL" in inspect.getsource(verify_official)
          and "_verify_maker(final_url" in inspect.getsource(verify_official))
        t("★★採用した型式名の規格印も照合する★★"
          "（旧機種のページが2名鑑でそろうと旧型式で新台を書けた・Codex24回目）",
          "規格印が確認できません" in inspect.getsource(gather)
          and retry_later(["型式名の規格印が確認できません（機種はL版なのに…）"])
          and "型式名の規格印が確認できません" not in str(NOT_RETRYABLE))

        # ★台帳へ移した機種が、次の保存で行列に蘇らない★
        #   （2026-08-01・複数夜の通しで見つけた。give_up_now が別読みして
        #     外していたので、ループ側の古い行列の保存が削除を打ち消していた）
        _real_store = _pend.STORE
        _real_lg = globals()["_record_issue"]
        _pend.STORE = os.path.join(_tmpdir, "pend_resurrect.json")
        globals()["_record_issue"] = lambda *a, **k: True
        try:
            _pd = _pend._empty()
            _stay = _pend.add(_pd, "残る機種", "https://m.example/stay/", "m",
                              "2026-09")
            _dead = _pend.add(_pd, "台帳行き", "https://m.example/dead/", "m",
                              "2026-09")
            _pend.save(_pd)
            give_up_now(_pd, _dead["queue_id"], "https://m.example/dead/",
                        "台帳行き", ["x"])
            _pend.mark_tried(_pd, _stay["queue_id"])           # ループの次の周
            _pend.save(_pd)
            _after = _pend.load()["items"]
            t("★★台帳へ移した機種が次の保存で蘇らない★★"
              "（毎晩蘇って行列に居座り、台帳にも同じ件が積まれ続けた・2026-08-01実機）",
              _dead["queue_id"] not in _after
              and _stay["queue_id"] in _after)
            t("　行列の保存は呼び出し元の1オブジェクトに一本化",
              "pend" in inspect.signature(give_up_now).parameters
              and "pend" in inspect.signature(finish_publish).parameters)
        finally:
            _pend.STORE = _real_store
            globals()["_record_issue"] = _real_lg
        t("★★コミットが通った直後に止まっても、次で分かる★★"
          "（WRITTEN のままコミット済みだと、やり直しが永久に失敗した・Codex22回目）",
          "_committed_on_top" in inspect.getsource(retry_push_first)
          and "parent=_head()" in inspect.getsource(push_after_publish))

        # ★★「文言が返る」ではなく「記事を作らない」ところまで見る★★
        #   （2026-07-31・Codex18回目。文言の試験しかしていなかったので、
        #     止める理由の一覧に入れ忘れていたことに気づけなかった）
        _nw._get = lambda u, timeout=20: (
            "<title>X</title><body>2019年4月 登場</body>")
        _old = run_one("L試験機", "https://m.example/products/slot/zzz/", "m", "")
        # ★★2026-09-18：登場年月は公開を止める理由から外した★★
        #   ★観測としては残す★（2AIが読んで判断する）
        t("　古い機種は、観測として残す（公開は止めない）",
          any("範囲外" in x for x in _old["problems"])
          and not any("範囲外" in x for x in _old["blocked"]))
        _nw._get = lambda u, timeout=20: (
            "<title>L試験機</title><body>2026年9月 登場</body>")
        _bad = run_one("L試験機", "https://m.example/products/slot/zzz/", "nosuch", "2026-09")
        # ★★2026-09-18：メーカー名簿は公開を止める理由から外した★★
        t("　名簿に無いメーカーは、観測として残す（公開は止めない）",
          any("名簿" in x for x in _bad["problems"])
          and not any("名簿" in x for x in _bad["blocked"]))
        # ★★材料が作れなくても、型のついた問いは機種の出口まで届く★★
        #   （2026-09-10・CodexのP0）★直す前は2か所で消えていた★＝
        #   ①本人性の失敗の問いが `vo` に置き去り
        #   ②材料なしの早期終了で合流していない
        #   ＝★いちばん読めていない機種ほど、問いが届かなかった★。
        _typed = _rf.question(_rf.ReadFailure(
            _rf.STAGE_IDENTITY_FACTS, "メーカー名と導入開始日が同じ表にある",
            requested_url="https://p-town.dmm.com/machines/5054",
            final_url="https://p-town.dmm.com/machines/5054",
            observations={"style_open": 3, "style_close": 2},
            raw="<html>x</html>"))
        _keep_vo = globals()["verify_official"]
        _keep_ga = globals()["gather"]
        globals()["verify_official"] = lambda *a, **k: {
            "problems": [], "release": "2026-09",
            "read_questions": [_typed]}
        globals()["gather"] = lambda *a, **k: {
            "name": "L試験機", "urls": [], "model_code": None,
            "material": None, "problems": ["材料がありません"],
            "read_questions": [], "unread": set(),
            "all_urls_complete": False}
        # ★呼ぶ側が材料の形を欠いていても落ちない★（2026-09-15・台帳#669）
        #   ★落ちると「試験が❌」ではなく「ただ落ちただけ」になり、
        #     守りが効いている証拠にならない★ので、ここで受け止める。
        _rq_crashed = ""
        try:
            try:
                _rq_out = run_one("L試験機",
                                  "https://m.example/products/slot/zzz/",
                                  "m", "2026-09")
            except Exception as _e_rq:                        # noqa: BLE001
                _rq_out, _rq_crashed = {}, f"{type(_e_rq).__name__}: {_e_rq}"
        finally:
            globals()["verify_official"] = _keep_vo
            globals()["gather"] = _keep_ga
        t("★★呼ぶ側が材料の形を欠いていても落ちない★★"
          "（2026-09-15・台帳#669。落ちると処理がその機種で丸ごと終わる）",
          not _rq_crashed)
        # ★★機械が1件も読めなくても、2AIの確定値がそこから使われる★★
        #   （2026-09-15・台帳#669／Codexの指摘で追加）
        #   ★これがこの直しの目的そのもの★＝直す前は、材料が作れない機種で
        #   `merge_into` に届く前に返っていたので、2AIがどれだけ正しく
        #   確定させても使われなかった。
        #   ★通しで見る★＝空の材料から始めて、確定値の合流が呼ばれ、
        #   その値が出口（out["adopted"]）まで出ることを確かめる。
        _keep_ga2 = globals()["gather"]
        _keep_mrg = _cv.merge_into
        _merge_called = {"n": 0}

        def _fake_merge(mat_, slug_, skip=(), rows=None):
            _merge_called["n"] += 1
            mat_["adopted"]["games_per_50"] = {
                "value": "50", "sources": ["https://a.example/1"],
                "_from": "confirmed_values"}
            return ["games_per_50"]

        globals()["gather"] = lambda *a, **k: {
            "name": "L試験機", "urls": [], "model_code": None,
            "material": empty_material(),
            "problems": ["名鑑の個別ページが 1 件しか見つかりません（2件以上が要る）"],
            "read_questions": [], "unread": set(),
            "all_urls_complete": False}
        _cv.merge_into = _fake_merge
        try:
            _mg_out = run_one("L試験機",
                              "https://p-town.dmm.com/machines/1",
                              "m", "2026-09")
        except Exception as _e_mg:                        # noqa: BLE001
            _mg_out = {"_crash": f"{type(_e_mg).__name__}: {_e_mg}"}
        finally:
            globals()["gather"] = _keep_ga2
            _cv.merge_into = _keep_mrg
        t("★★材料が1件も読めなくても、2AIの確定値を合流させる所まで進む★★"
          "（★直す前はここへ届かず、いちばん助けが要る機種で使われなかった★）",
          _merge_called["n"] == 1 and "_crash" not in _mg_out)
        t("　合流した確定値は、その機種の出口まで出る",
          any("50" in str(x) or "ゲーム" in str(x)
              for x in (_mg_out.get("adopted") or [])))
        # ★★メーカー照合の控えを読めないなら、確定値があっても作らない★★
        #   （2026-09-15・CodexのP0）
        #   ★直す前★＝この関門は名簿に無く、「名鑑が2件に届かない」の
        #   **ついで**で止まっていただけだった（罠㊳）。
        #   件数で止めるのをやめた瞬間、★控えを読めないまま
        #   2AIの確定値だけで公開できる★状態になっていた。
        #   ★通しで見る★＝合流は実際に起き、それでも記事は作られないこと。
        #   ★隣の守りに助けられない形にする★（罠④・罠㉚）＝
        #   本人性の確認を通しておかないと「メーカーが名簿にありません」で
        #   先に止まり、★関門を消しても同じ結果になる★（実際そうなっていた）。
        #   ★止めた理由の文まで見る★＝件数ではなく、この関門で止まったこと。
        _keep_ga4 = globals()["gather"]
        _keep_vo4 = globals()["verify_official"]
        _keep_mrg2 = _cv.merge_into
        _merge2 = {"n": 0}

        def _fake_merge2(mat_, slug_, skip=(), rows=None):
            _merge2["n"] += 1
            mat_["adopted"]["games_per_50"] = {
                "value": "50", "sources": ["https://a.example/1"],
                "_from": "confirmed_values"}
            return ["games_per_50"]

        globals()["verify_official"] = lambda *a, **k: {
            "problems": [], "release": "2026-09", "read_questions": []}
        globals()["gather"] = lambda *a, **k: {
            "name": "L試験機", "urls": [], "model_code": None,
            "material": empty_material(),
            "problems": [MAKER_CACHE_UNREADABLE
                         + "メーカー照合の控えを読めません（壊れています）"],
            "read_questions": [], "unread": set(),
            "all_urls_complete": False}
        _cv.merge_into = _fake_merge2
        try:
            _uc_out = run_one("L試験機",
                              "https://p-town.dmm.com/machines/1",
                              "sammy", "2026-09")
        except Exception as _e_uc:                        # noqa: BLE001
            _uc_out = {"_crash": f"{type(_e_uc).__name__}: {_e_uc}"}
        finally:
            globals()["gather"] = _keep_ga4
            globals()["verify_official"] = _keep_vo4
            _cv.merge_into = _keep_mrg2
        _uc_blocked = [str(x) for x in (_uc_out.get("blocked") or [])]
        t("★★メーカー照合の控えを読めないときは、"
          "2AIの確定値が合流しても記事を作らない★★"
          "（★過去に「使わない」と決めたページがあるかも分からないため★）",
          _merge2["n"] == 1 and "_crash" not in _uc_out
          and not _uc_out.get("preview")
          and any(MAKER_CACHE_UNREADABLE in x for x in _uc_blocked))
        t("　（対照）止まった理由は、ほかの守りではなくこの関門",
          _uc_blocked == [x for x in _uc_blocked
                          if MAKER_CACHE_UNREADABLE in x])
        # ★★部分的な辞書を渡されても落ちない★★（2026-09-15・Codexの指摘）
        #   ★`or empty_material()` では直らない★＝{"adopted": {}} は truthy。
        _keep_ga3 = globals()["gather"]
        globals()["gather"] = lambda *a, **k: {
            "name": "L試験機", "urls": [], "model_code": None,
            "material": {"adopted": {}},
            "problems": [], "read_questions": [], "unread": set(),
            "all_urls_complete": False}
        _pd_crash = ""
        try:
            run_one("L試験機", "https://p-town.dmm.com/machines/1",
                    "m", "2026-09")
        except Exception as _e_pd:                        # noqa: BLE001
            _pd_crash = f"{type(_e_pd).__name__}: {_e_pd}"
        finally:
            globals()["gather"] = _keep_ga3
        t("★★足りない項目のある材料を渡されても落ちない★★"
          "（★部分的な辞書は truthy なので、『無いときだけ』では直らない★）",
          not _pd_crash)
        # ★埋めるだけ・在るものは書き換えない★（これを外すと材料が丸ごと消える）
        _nm = normalize_material({"adopted": {"x": 1}, "czs": {"adopted": []}})
        t("★★足りない項目を埋めるだけで、渡されたものは書き換えない★★"
          "（★埋めるのをやめると、材料が丸ごと空に化ける★）",
          _nm["adopted"] == {"x": 1} and "resets" in _nm
          and isinstance(_nm.get("thin"), dict))
        # ★★空の材料を、本物の合流に通す★★（2026-09-15・Codexの指摘）
        #   ★偽物の合流では捕まらない★＝あちらは基本スペック直下しか触らない。
        #   本物は箱ごとに `rows.append(row)` するので、
        #   ★箱の形が比較器と違う（辞書）と、そこで落ちて値が合流しない★。
        _mf_bad = []
        for _k in MODULE_FIELDS:
            _box = empty_material()[_k]
            for _kk in ("adopted", "need_third"):
                if not isinstance(_box.get(_kk), list):
                    _mf_bad.append(f"{_k}.{_kk}")
        t("★★モジュールの箱は、比較器と同じ形（並び）で持つ★★"
          "（★辞書にすると、確定値の合流でその項目だけ落ちる★）",
          not _mf_bad)
        _cv_probe = {"n": 0}
        _keep_stamp = getattr(_cv, "for_slug_checked", None)
        if _keep_stamp is not None:
            def _one_reset(slug_):
                _cv_probe["n"] += 1
                return {"reset": {
                    "value": {"kind": "reset", "value": "有利区間引継ぎ"},
                    "sources": [{"url": "https://a.example/1", "quote": "リセットは"},
                                {"url": "https://b.example/1", "quote": "リセットは"}],
                    "why": "試験", "agreed_by": ["claude", "codex"]}}

            _cv.for_slug_checked = _one_reset
            _mat_real = empty_material()
            _real_crash = ""
            try:
                _cv.merge_into(_mat_real, "zzz_fake")
            except Exception as _e_cv:                    # noqa: BLE001
                _real_crash = f"{type(_e_cv).__name__}: {_e_cv}"
            finally:
                _cv.for_slug_checked = _keep_stamp
            t("★★空の材料に、本物の合流でリセットの確定値を足せる★★"
              "（★箱の形が違うと、ここで落ちてその値が永久に入らない★）",
              not _real_crash)
            # ★★中まで壊れた材料でも、本物の合流が通る★★
            #   （2026-09-15・CodexのP2）＝浅く見るだけだと
            #   `{"resets": {"adopted": {}}}` が素通りして、合流で落ちる。
            _cv.for_slug_checked = _one_reset
            _mat_deep = normalize_material({"resets": {"adopted": {}}})
            _deep_crash, _deep_added = "", []
            try:
                _deep_added = _cv.merge_into(_mat_deep, "zzz_fake")
            except Exception as _e_dp:                    # noqa: BLE001
                _deep_crash = f"{type(_e_dp).__name__}: {_e_dp}"
            finally:
                _cv.for_slug_checked = _keep_stamp
            t("★★中まで壊れた材料でも、直したうえで確定値が入る★★"
              "（★行が実際に足されたことまで見る★）",
              not _deep_crash and _deep_added
              and len(_mat_deep["resets"]["adopted"]) == 1)
        t("★★材料が作れなくても、型のついた問いが機種の出口まで届く★★"
          "（★いちばん読めていない機種ほど消えていた★）",
          any("IDENTITY_FACTS" in str(q)
              for q in (_rq_out.get("ask_2ai") or [])))

        _real_cats2 = _nw.CATALOGS
        _nw.CATALOGS = os.path.join(_tmpdir, "こわれている.json")
        with open(_nw.CATALOGS, "w", encoding="utf-8") as _f:
            _f.write("{ こわれた")
        _brk = run_one("L試験機", "https://m.example/products/slot/zzz/", "m", "2026-09")
        _nw.CATALOGS = _real_cats2
        # ★★2026-09-18：メーカー名簿は公開を止める理由から外した★★
        t("　名簿を読めないことは、観測として残す（公開は止めない）",
          any("名簿" in x for x in _brk["problems"])
          and not any("名簿" in x for x in _brk["blocked"]))

        r = run_one("L試験機", "https://m.example/products/slot/zzz/", "m", "2026-09")
        t("★既定では書き込まない（dry-run）★", r["wrote"] == [])
        # ★★いま発行してよい版そのものを要求する★★
        #   （2026-08-26・Codex29回目。★前は `in SCHEMAS` にしていた★＝
        #     「どちらの版でも合格」なので、**v2を発行しても試験が緑のまま**だった。
        #     凍結している間は、切り替えたら試験が落ちるのが正しい。）
        t("　組み立てた結果を返す（中身を見てから書ける）",
          r["preview"]["machine"]["publication_policy"]
          == _pdz.EMIT_SCHEMA
          and "status" not in r["preview"]["machine"])
        t("　slugは公式URLから作る", r["slug"] == "zzz")

        _sl.read_page = lambda u, n, **k: {"url": u, "host": u.split("/")[2], "ok": True,
                                      "reason": "OK", "fields": {}}
        r2 = run_one("L試験機", "https://m.example/products/slot/zzz/", "m", "2026-09")
        t("★★材料がゼロなら記事を作らない★★",
          "preview" not in r2 and any("採用できた材料" in p for p in r2["problems"]))

        # -------- Codexの反例（2026-07-31・自分で再現を確認してから修正）
        _sl.read_page = lambda u, n, **k: {
            "url": u, "host": u.split("/")[2], "ok": True, "reason": "OK",
            "fields": {"payout_rate": {"1": "97.3%"}}}
        _mc.lookup = lambda u, n, **k: {"url": u, "identity_ok": True, "model_code": None,
                                   "reason": "MODEL_CODE_NOT_FOUND", **_MKC(k)}
        r3 = run_one("L試験機", "https://m.example/products/slot/zzz/", "m", "2026-09")
        # ★2026-08-09・運営者決定で契約が変わった★
        #   以前は「型式名が確定しなければ記事を作らない」だった。
        #   ところが型式名を載せているのは P-WORLD だけ（実測）で、
        #   DMMは描画して読んでも載せていない＝独立2出典は原理的にそろわず、
        #   4夜連続で1件も公開できなかった。
        #   型式は記事に書かず同定にだけ使う方針へ変更。よって
        #   「まだ載っていない」では止めない（同定は名鑑2件＋公式名一致で担保）。
        t("★★型式名が無くても、同定が取れていれば記事を作る★★"
          "（載せているのがP-WORLDだけなので、待っても永久にそろわない）",
          "preview" in r3 and not any("型式名" in x for x in r3["blocked"]))

        # ★取り違えを防ぐ検査は残す★＝型式が名鑑ごとに食い違うなら作らない
        _mc.lookup = lambda u, n, **k: {
            "url": u, "identity_ok": True, "reason": "OK",
            "model_code": "L1" if "chonborista.com" in u else "L9", **_MKC(k)}
        r3b = run_one("L試験機", "https://m.example/products/slot/zzz/", "m", "2026-09")
        t("★★型式名が名鑑ごとに食い違うときは作らない★★（別機種の資料が混じっている）",
          "preview" not in r3b
          and any("食い違" in x for x in r3b["blocked"]))

        _mc.lookup = lambda u, n, **k: {"url": u, "identity_ok": True, "model_code": "L1", "reason": "OK", **_MKC(k)}
        _di.find = lambda n, c=None: {"results": {
            "a": {"state": "FOUND", "url": "https://chonborista.com/1", "why": "",
                  "candidates": [], "surfaces": "1/1", "index_size": 9, "problems": []},
            "b": {"state": "FOUND", "url": "https://nana-press.com/1", "why": "",
                  "candidates": [], "surfaces": "1/1", "index_size": 9, "problems": []},
            "c": {"state": "AMBIGUOUS_CANDIDATES", "url": None, "why": "候補が3件",
                  "candidates": [1, 2, 3], "surfaces": "1/1", "index_size": 9,
                  "problems": []}}}
        r4 = run_one("L試験機", "https://m.example/products/slot/zzz/", "m", "2026-09")
        t("★★使わない3件目の名鑑が曖昧でも、成立した2票を捨てない★★"
          "（永久理由扱いで即・台帳送りになっていた・Codex27回目）",
          not any("AMBIGUOUS" in x for x in r4.get("problems") or []))
        # ★票が成立しなかった時は、3件目の曖昧さも残す★（Codex28回目）
        _real_lookup28 = _mc.lookup
        _mc.lookup = lambda u, n, **k: {"url": u, "identity_ok": True, "model_code": None,
                                   "reason": "MODEL_CODE_NOT_FOUND", **_MKC(k)}
        r4c = run_one("L試験機", "https://m.example/products/slot/zzz/", "m", "2026-09")
        _mc.lookup = _real_lookup28
        t("★★票が成立しなければ、使わなかった名鑑の曖昧さも問題として残す★★"
          "（URL2件=2票ではない・Codex28回目）",
          any("AMBIGUOUS" in x for x in r4c.get("problems") or []))
        _di.find = lambda n, c=None: {"results": {
            "a": {"state": "FOUND", "url": "https://chonborista.com/1", "why": "",
                  "candidates": [], "surfaces": "1/1", "index_size": 9, "problems": []},
            "c": {"state": "AMBIGUOUS_CANDIDATES", "url": None, "why": "候補が3件",
                  "candidates": [1, 2, 3], "surfaces": "1/1", "index_size": 9,
                  "problems": []}}}
        r4b = run_one("L試験機", "https://m.example/products/slot/zzz/", "m", "2026-09")
        # ★★2026-09-18：候補が複数で決められないのも2AIへ回す★★
        t("　2票に満たないときの曖昧は、観測として残す（公開は止めない）",
          any("AMBIGUOUS" in x for x in r4b["problems"])
          and not any("AMBIGUOUS" in x for x in r4b["blocked"]))

        real_get, real_page = _nw._get, _mc.page_is_machine
        try:
            _nw._get = lambda u, timeout=20: "<title>ぜんぜん別の機種</title>"
            _mc.page_is_machine = real_page
            v = verify_official(
                "Lすーぱぁびん娘",
                "https://m.example/products/slot/other/")["problems"]
            t("★★公式ページが別機種なら止める★★"
              "（機種Aの名前＋機種BのURLで記事ができた穴・実際に再現した）",
              any("一致しません" in x for x in v))
            _nw._get = lambda u, timeout=20: (
                "<title>Lすーぱぁびん娘（SP） | EXAMPLE</title>"
                "<body>パチスロ 2026年9月 登場</body>")
            v2 = verify_official(
                "Lすーぱぁびん娘",
                "https://m.example/products/slot/lbinko/", "m")["problems"]
            t("★★派生機の公式URL（…（SP）|社名）を本機として通さない★★"
              "（公式だけ尾部検査を外していて通っていた・Codex27回目）",
              any("一致しません" in x for x in v2))
            # ★個別ページに年月が無くても、公式一覧の控えで通る★（Codex27回目）
            _nw._get = lambda u, timeout=20: (
                "<title>Lすーぱぁびん娘|EXAMPLE</title><body>パチスロの本文に年月なし</body>")
            _LIST_HINT_CACHE.clear()
            _LIST_HINT_CACHE["m"] = {
                "https://m.example/products/slot/lbinko/": "2026-09"}
            v3 = verify_official("Lすーぱぁびん娘",
                                 "https://m.example/products/slot/lbinko/", "m")
            _LIST_HINT_CACHE.clear()
            t("★★個別に年月が無くても、公式一覧のカードの年月で通せる★★"
              "（サミーは一覧に「2026.9」・個別には無し・Codex27回目）",
              v3["release"] == "2026-09"
              and not any("書かれていません" in x for x in v3["problems"]))
            # ★パチンコ機のページは公開前の照合で止まる★（Codex28〜29回目）
            #   共通ナビに「パチスロ」があっても、題・見出しに回胴機の証拠が
            #   無ければ通さない（ページ全体の語では判定しない）。
            _nw._get = lambda u, timeout=20: (
                "<title>コスモアタック|EXAMPLE</title>"
                "<nav>パチンコ・パチスロ製品情報</nav>"
                "<h1>ぱちんこコスモアタック</h1>"
                "<body>ぱちんこ新台のご案内 2026年9月 登場</body>")
            v4 = verify_official("コスモアタック",
                                 "https://m.example/products/slot/cosmo/", "m")
            t("★★本文ナビの「パチスロ」だけではパチンコ機を通さない★★"
              "（題・H1の機種固有領域で判定・Codex29回目）",
              any("パチスロのページに見えません" in x for x in v4["problems"])
              and _blocking(["パチスロのページに見えません（題・見出しに回胴機の証拠が無い）"]))
            _nw._get = lambda u, timeout=20: (
                "<title>スマスロ コスモアタック|EXAMPLE</title>"
                "<body>パチスロ 2026年9月 登場</body>")
            v4b = verify_official("スマスロ コスモアタック",
                                  "https://m.example/products/slot/cosmo/", "m")
            t("　題に回胴機の証拠（スマスロ等）があれば通る",
              not any("パチスロのページに見えません" in x for x in v4b["problems"]))
            # ★既知URLの中身のすり替えを見つける★（Codex28回目）
            _seen28 = {"schema": "seen-machine-urls/v1", "makers": {"m": {
                "urls": ["https://m.example/products/slot/aaa/"], "count": 1}},
                "known_titles": {"https://m.example/products/slot/aaa/":
                                 "前の機種|EXAMPLE"}}
            _out28 = {"problems": []}
            _nw._get = lambda u, timeout=20: "<title>新しい別機種|EXAMPLE</title>"
            _real_lg28 = globals()["_record_issue"]
            globals()["_record_issue"] = lambda *a, **k: True
            try:
                recheck_known("m", {"new": []}, _seen28, _out28)
            finally:
                globals()["_record_issue"] = _real_lg28
            t("★★既知URLの題が変わったら台帳に残して知らせる★★"
              "（使い回しは差分0件で黙って見逃していた・Codex28〜29回目）",
              any("変わりました" in x for x in _out28["problems"])
              and _seen28["known_titles"]["https://m.example/products/slot/aaa/"]
              == "新しい別機種|EXAMPLE")
            t("　読めなかったURLも巡回の末尾へ送る（同じ3件で詰まらない）",
              "checked[url] = _date.today().isoformat()   # ★試したら必ず末尾へ★"
              in inspect.getsource(recheck_known))
            _src_pp = inspect.getsource(push_after_publish)
            t("★★pushするSHAは関所に入る前に固定し、後で増えたら出さない★★"
              "（関所の後のHEAD取り直しで未検査コミットを出せた・Codex35回目）",
              _src_pp.index("checked_sha = _head()")
              < _src_pp.index("コミットしたあと、もう一度関所")
              and "関所の後にコミットが増えています" in _src_pp)
            # ★www差のある名簿でも正しい場所として通す★（Codex35回目）
            _cats35 = _sj.read_json(_nw.CATALOGS, expect=dict)
            _cats35["catalogs"]["w"] = {
                "name": "ダブル", "status": "ACTIVE",
                "list_url": "https://www.w.example/products/slot/",
                "link_prefix": "https://www.w.example/products/slot/"}
            with open(_nw.CATALOGS, "w", encoding="utf-8") as _f35:
                json.dump(_cats35, _f35, ensure_ascii=False)
            t("★★www・https差だけなら「メーカーの場所」として通す★★"
              "（転送許可と食い違い、正しい新台を永久拒否できた・Codex35回目）",
              _verify_maker("https://w.example/products/slot/shin1/", "w") == []
              and _verify_maker("https://yoso.example/products/slot/x/", "w") != [])
            t("★★メンテ画面の理由はやり直す価値がある★★"
              "（36回目で足すと言って足し忘れていた・Codex37回目）",
              retry_later(["公式ページが読める状態ではありません（『メンテナンス中』）"]))
            _nw._get = lambda u, timeout=20: (
                "<title>Access Denied</title><p>ただいまメンテナンス中です</p>")
            v5 = verify_official("Lすーぱぁびん娘",
                                 "https://m.example/products/slot/lbinko/", "m")
            t("★★公開前の照合でもメンテ画面を永久理由にしない★★（Codex37回目）",
              any("読める状態ではありません" in x for x in v5["problems"])
              and not any("一致しません" in x for x in v5["problems"]))
            t("★★読み直せた時は待ち行列の名前を公式の現在値へ置き換える★★"
              "（エラー題の名前がorのせいで直らなかった・Codex38回目）",
              "名前を公式の現在値に直します" in inspect.getsource(fill_missing)
              and " or (c.get" not in inspect.getsource(fill_missing))
            # ★★名簿に足された社を、待ち行列にも効かせる★★（2026-08-17）
            #   ★直す前はここが通らなかった★＝控えに入った時点で名簿に
            #   無かった社は maker が空のまま固定され、あとで名簿へ足しても
            #   毎晩「名前かメーカーが取れない」で飛ばされ続けた。
            import dmm_machine as _dm_fm
            _real_dm_fetch = _dm_fm.fetch
            _dm_fm.fetch = lambda mid, get=None: {
                "id": mid, "heading": "LB試験機X-300 （新台スマスロ）パチスロ｜天井",
                "maker": "清龍ジャパン", "release_date": "2026-08-03",
                "model_code": "", "has_model_code": False,
                "url": f"https://p-town.dmm.com/machines/{mid}"}
            try:
                _w_no_maker = fill_missing(
                    {"name": "LB試験機X-300", "maker": "",
                     "identity_url": "https://p-town.dmm.com/machines/5089",
                     "release": "2026-08"})
                _w_unknown = fill_missing(
                    {"name": "LB試験機X-300", "maker": "",
                     "identity_url": "https://p-town.dmm.com/machines/5089",
                     "release": "2026-08"})
            finally:
                _dm_fm.fetch = _real_dm_fetch
            t("★★名簿に載ったメーカーは、待ち行列でも結び直す★★"
              "（足しても直らず、その機種を永久に公開できなかった）",
              _w_no_maker.get("maker") == "seiryu_japan")
            t("　（対照）既に入っている値は上書きしない",
              fill_missing(dict(_w_unknown, maker="daitogiken")).get("maker")
              == "daitogiken")
            # ★★名簿に無い社は DMM の表示名で結ぶ★★（2026-10-10）
            #   ★直す前★＝L牙狼（サンセイR&D）が12晩「名前かメーカーが取れない」で
            #   飛ばされ、人が名簿へ足すのを待っていた。
            _dm_fm.fetch = lambda mid, **_k: {
                "id": mid, "heading": "L牙狼 闇を照らす者 （新台スマスロ）パチスロ｜天井",
                "maker": "サンセイR&D", "release_date": "2026-11-04",
                "release_precision": "day",
                "model_code": "", "has_model_code": False,
                "url": f"https://p-town.dmm.com/machines/{mid}"}
            try:
                _w_garo = fill_missing(
                    {"name": "L牙狼 闇を照らす者", "maker": "",
                     "identity_url": "https://p-town.dmm.com/machines/5121",
                     "release": "2026-11"})
                _v_garo = _verify_dmm(
                    "L牙狼 闇を照らす者", "https://p-town.dmm.com/machines/5121",
                    "dmm:サンセイR&D", "2026-11", expect_maker="サンセイR&D",
                    require_recent=False)
                _v_garo_ng = _verify_dmm(
                    "L牙狼 闇を照らす者", "https://p-town.dmm.com/machines/5121",
                    "dmm:サンセイ", "2026-11", require_recent=False)
            finally:
                _dm_fm.fetch = _real_dm_fetch
            t("★★名簿に無い社は、待ち行列で DMM の表示名に結ぶ★★"
              "（人が名簿へ足すのを待って12晩止まっていた）",
              _w_garo.get("maker") == "dmm:サンセイR&D")
            t("　DMMの表示名の呼び名で、機種ページの同定が通る",
              not _v_garo["problems"])
            t("　（対照）表示名が違えばメーカーの食い違いで止まる（推測で結ばない）",
              any("メーカーが食い違います" in x for x in _v_garo_ng["problems"]))
            # ★★自機種のタグを渡されたら見出しの照合まで届ける★★（2026-11-09・更新タスクの自己修正）
            #   ★直す前★＝名前にスマスロ・Lが無い機種（モグモグ風林火山 大海戦の巻）は、
            #   DMMの見出しに「スマスロ」が付いた日から本人性の確かめ直しで毎朝止まった。
            _dm_fm.fetch = lambda mid, **_k: {
                "id": mid, "heading": "モグモグ風林火山 大海戦の巻 スマスロ パチスロ",
                "maker": "ネット", "release_date": "2026-09-07",
                "release_precision": "day",
                "model_code": "Lモグモグ風林火山 大海戦の巻ZB", "has_model_code": True,
                "url": f"https://p-town.dmm.com/machines/{mid}"}
            try:
                _v_mogu = _verify_dmm(
                    "モグモグ風林火山 大海戦の巻", "https://p-town.dmm.com/machines/5059",
                    "net", "2026-09-07", expect_maker="ネット",
                    require_recent=False, my_tags={"smart"})
                _v_mogu_ng = _verify_dmm(
                    "モグモグ風林火山 大海戦の巻", "https://p-town.dmm.com/machines/5059",
                    "net", "2026-09-07", expect_maker="ネット",
                    require_recent=False)
            finally:
                _dm_fm.fetch = _real_dm_fetch
            # ★★本人性確認で導入日が延期・未定と分かったら、ふつうの失敗と分けて返す★★（Codex review440 の1）
            def _pdu_v(mid, **_k):
                _e = _dm_fm.PageDayUndecided(_dm_fm.RELEASE_UNDECIDED_MARK + ": 機種ページは 2026-12-21 ですが、2AIが延期・未定と記録しています")
                _e.heading, _e.page_day = "モグモグ風林火山 大海戦の巻 パチスロ", "2026-12-21"
                raise _e
            def _tbd_v(mid, heading="モグモグ風林火山 大海戦の巻 パチスロ", **_k):
                _e = _dm_fm.ReleaseUndecided(_dm_fm.RELEASE_UNDECIDED_MARK + ": 未定")
                _e.heading = heading
                raise _e
            try:
                _vs_u = []
                for _f in (_pdu_v, _tbd_v, lambda mid, **_k: _tbd_v(mid, heading="L 別の機種X")):
                    _dm_fm.fetch = _f
                    _vs_u.append(_verify_dmm("モグモグ風林火山 大海戦の巻", "https://p-town.dmm.com/machines/5059",
                                             "net", "2026-12", expect_maker="ネット", require_recent=False))
                _dm_fm.fetch = lambda mid, **_k: {
                    "id": mid, "heading": "モグモグ風林火山 大海戦の巻 パチスロ", "maker": "ネット",
                    "release_date": "2026-12-24", "release_precision": "day", "model_code": "", "has_model_code": False,
                    "release_from_calendar": True, "page_day_overruled": "2026-12-21",
                    "url": f"https://p-town.dmm.com/machines/{mid}"}
                _v_ovr = _verify_dmm("モグモグ風林火山 大海戦の巻", "https://p-town.dmm.com/machines/5059",
                                     "net", "2026-12", expect_maker="ネット", require_recent=False)
            finally:
                _dm_fm.fetch = _real_dm_fetch
            t("★★本人性確認で延期と記録した日付・「未定」と分かったら印を返す（別の機種の名前のページなら返さない）★★（Codex review440 の1）",
              [x.get("release_undecided") for x in _vs_u] == ["2026-12-21", True, None]
              and [(x.get("page_read") or {}).get("dmm_machine_id") for x in _vs_u] == ["5059", "5059", None])
            t("★★本人性確認でカレンダーの日付で読んだときも、延期と記録した機種ページの日付を証拠に残す★★（Codex review440 の2）",
              (_v_ovr.get("identity_evidence") or {}).get("page_day_overruled") == "2026-12-21"
              and (_v_ovr.get("page_read") or {}).get("page_day_overruled") == "2026-12-21")
            t("★★自機種のタグ（型式名からスマスロ）を渡せば、見出しに『スマスロ』があっても通る★★"
              "（pw_10523 が毎朝止まっていた）",
              not any("機種名が機種ページと合いません" in x for x in _v_mogu["problems"]))
            t("　（対照）タグを渡さなければ今までどおり名前だけで判定して止まる",
              any("機種名が機種ページと合いません" in x for x in _v_mogu_ng["problems"]))
            # ★★DMMで日まで分かった導入日と「未定」を、待ち行列に残す★★
            #   （2026-10-02。日が無いと番兵が月の1日で読んで誤って知らせ、
            #     未定の機種は毎朝「作れていない」と出ていた）
            _dm_fm.fetch = lambda mid, get=None: {
                "id": mid, "heading": "LB試験機X-300 （新台スマスロ）パチスロ｜天井",
                "maker": "清龍ジャパン", "release_date": "2026-10-19",
                "model_code": "", "has_model_code": False,
                "url": f"https://p-town.dmm.com/machines/{mid}"}
            try:
                _w_day = fill_missing(
                    {"name": "LB試験機X-300", "maker": "seiryu_japan",
                     "identity_url": "https://p-town.dmm.com/machines/5089",
                     "release": "2026-10", "release_tbd": True, "page_undecided": True})
                # ★★2AIが正しいと決めたカレンダーの日付で読めた晩は、記事づくりには進むが「未定」の印は残す★★（Codex review420 の2）
                _real_day_f = _dm_fm.fetch
                _dm_fm.fetch = lambda mid, get=None: dict(_real_day_f(mid), release_date="2026-12-07",
                                                          release_from_calendar=True)
                _w_calday = fill_missing(
                    {"name": "LB試験機X-300", "maker": "seiryu_japan",
                     "identity_url": "https://p-town.dmm.com/machines/5089",
                     "release": "2026-12", "release_tbd": True, "page_undecided": True})

                def _tbd(mid, get=None, heading="LB試験機X-300 （新台スマスロ）パチスロ｜天井"):
                    _e = _dm_fm.ReleaseUndecided("導入開始日は未定です: 未定")
                    _e.heading = heading
                    raise _e
                _dm_fm.fetch = _tbd
                _w_tbd = fill_missing(
                    {"name": "LB試験機X-300", "maker": "seiryu_japan",
                     "identity_url": "https://p-town.dmm.com/machines/5089",
                     "release": ""})
                # ★★別の機種の名前のページ（未定・日付つき）では、機種ページ由来の印と日付を書き換えない★★（Codex review425 の1）
                _dm_fm.fetch = lambda mid, get=None: _tbd(mid, heading="L 別の機種Y")
                _w_tbd_other = fill_missing(
                    {"name": "LB試験機X-300", "maker": "seiryu_japan",
                     "identity_url": "https://p-town.dmm.com/machines/5089",
                     "release": "2026-12", "release_day": "2026-12-21", "page_release": "2026-12-21"})
                _dm_fm.fetch = lambda mid, get=None: dict(_real_day_f(mid), heading="L 別の機種Y",
                                                          release_date="2027-03-08")
                _w_ok_other = fill_missing(
                    {"name": "LB試験機X-300", "maker": "seiryu_japan",
                     "identity_url": "https://p-town.dmm.com/machines/5089",
                     "release": "2026-12", "page_release": "2026-12-21", "page_undecided": True})
            finally:
                _dm_fm.fetch = _real_dm_fetch
            t("★★DMMで日まで分かったら待ち行列に日を残す★★（年月の欄は変えない）",
              _w_day.get("release_day") == "2026-10-19"
              and _w_day.get("release") == "2026-10")
            t("　取れた晩は「導入日を確かめた日」を残す（打ち切りの前提・review201）",
              _w_day.get("release_checked") == _pend._today())
            t("　導入日が決まったら「未定」の印を外す（機種ページの「未定」の印も）",
              "release_tbd" not in _w_day and "page_undecided" not in _w_day)
            t("★★2AIが正しいと決めたカレンダーの日付で読めた晩は、記事づくりの印は外し、機種ページの「未定」の印は残す★★",
              "release_tbd" not in _w_calday and _w_calday.get("page_undecided") is True
              and _w_calday.get("release_day") == "2026-12-07")
            t("　機種ページで確かめた日付は page_release に残す（カレンダー由来の読みは残さない・Codex review423）",
              _w_day.get("page_release") == "2026-10-19" and "page_release" not in _w_calday)
            t("★★DMMが「未定」と書いていれば印を付ける★★（番兵が知らせないため・機種ページの「未定」の印も）",
              _w_tbd.get("release_tbd") is True and _w_tbd.get("page_undecided") is True)
            t("★★別の機種の名前のページの「未定」では、機種ページの印を付けず確かめた日付も消さない★★（Codex review425 の1）",
              "page_undecided" not in _w_tbd_other and _w_tbd_other.get("page_release") == "2026-12-21"
              and "release_tbd" not in _w_tbd_other and _w_tbd_other.get("release_day") == "2026-12-21"
              and _w_tbd_other.get("_name_conflict"))
            t("★★別の機種の名前のページが日付を書いていても、確かめた日付と印を書き換えない★★（Codex review425 の1）",
              _w_ok_other.get("page_release") == "2026-12-21" and _w_ok_other.get("page_undecided") is True
              and _w_ok_other.get("_name_conflict"))
            # ★★DMMの機種ページが404なら、404の晩を数える（ほかの失敗では数えない）★★（2026-11-14・5118→5147）
            def _gone(mid, get=None):
                raise _dm_fm.MachineError("取得できません（HTTP 404）", observations={"http_status": 404})

            def _down(mid, get=None):
                raise _dm_fm.MachineError("取得できません（HTTP 503）", observations={"http_status": 503})
            try:
                _dm_fm.fetch = _gone
                _w_gone = fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan",
                                        "identity_url": "https://p-town.dmm.com/machines/5089", "release": "2026-12"})
                _dm_fm.fetch = _down
                _w_down = fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan",
                                        "identity_url": "https://p-town.dmm.com/machines/5089", "release": "2026-12"})
                _dm_fm.fetch = _tbd
                _w_back2 = fill_missing(dict(_w_gone))
            finally:
                _dm_fm.fetch = _real_dm_fetch
            t("★★DMMの機種ページが404の晩を数える（503などほかの失敗では数えない）★★",
              (_w_gone.get("page_gone") or {}).get("nights") == 1 and "page_gone" not in _w_down)
            t("　ページがまた読めたら（未定でも）404の数をやめる", "page_gone" not in _w_back2)
            _src_loop = _ins_pg.getsource(main) if (_ins_pg := __import__("inspect")) else ""
            t("　（配線）夜の処理が、見直しのあとで今晩ページの無い行を記事づくりへ進めない（機械が外しもしない）",
              "if _pend.page_gone_tonight(work):" in _src_loop
              and _src_loop.index("work = fill_missing(work)") < _src_loop.index("if _pend.page_gone_tonight(work):")
              and "retire_gone" not in _src_loop and "page_gone_retire" not in _src_loop)
            t("　（配線）夜の処理が、機種を回し終えたあとで待ち行列の問いを2AIへ出す",
              "    pending_questions(pend)\n" in _src_loop
              and _src_loop.index("for work in pick_work(pend):") < _src_loop.index("    pending_questions(pend)\n"))
            _pq = _pend._empty()
            _pend.add(_pq, "L試験の振り直し機", "https://p-town.dmm.com/machines/5118", "m", "2026-12", source_machine_id="5118")
            _pend.add(_pq, "試験の振り直し機", "https://p-town.dmm.com/machines/5147", "m", "2026-12", source_machine_id="5147")
            _pend.note_page_gone(_pq["items"]["q_0001"])
            _pqs = pending_questions(_pq)
            t("★★名前の芯が同じ2行は、2AIへ「同じ機種か」を問いとして出す（機械はまとめない）★★",
              [q["kind"] for q in _pqs] == ["pending_same"] and len(_pq["items"]) == 2
              and "pending_same.py --apply" in _pqs[0]["text"])
            # ★★カレンダーの日付（2日以内に見たものだけ）を、機種ページが未定のときに使う★★（2026-11-11・運営者の判断「2A」）
            _cdk = [calendar_day({"calendar_day": "2026-12-07", "calendar_seen": "2026-11-10"}, "2026-11-11"),
                   calendar_day({"calendar_day": "2026-12-07", "calendar_seen": "2026-11-08"}, "2026-11-11"),
                   calendar_day({"calendar_day": "2026-12", "calendar_seen": "2026-11-11"}, "2026-11-11"),
                   calendar_day({"release_day": "2026-12-21", "calendar_day": "2026-12-21",
                                 "release_seen": "2026-11-11"}, "2026-11-11"),
                   calendar_day({"calendar_day": "2026-12-07"}, "2026-11-11")]
            t("★★カレンダーの日付は、カレンダー専用の欄で日まであって2日以内に見たものだけ使う★★"
              "（機種ページから取った日付と release_seen では使わない・Codexの指摘）",
              _cdk == ["2026-12-07", "", "", "", ""])
            _keep_cal = dict(_dm_fm._CALENDAR_DAYS)
            import release_verdict as _rv_t
            _keep_rv, _keep_lg = _rv_t.STORE, globals()["_log"]
            _rv_t.STORE = os.path.join(_tmpdir, "release_verdicts_fill.json")
            _said = []
            try:
                _dm_fm._CALENDAR_DAYS.clear()
                _dm_fm.fetch = _tbd
                globals()["_log"] = lambda m: _said.append(str(m)) or True
                # ★★2AIの判断が無ければカレンダーの日付を渡さず、食い違いを2AIへ問う★★（2026-12-20・運営者の判断「A」）
                _w_q = fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan",
                                     "identity_url": "https://p-town.dmm.com/machines/5089",
                                     "calendar_day": "2026-12-07", "calendar_seen": _pend._today()})
                _hint_none = dict(_dm_fm._CALENDAR_DAYS)
                _asked = [x for x in _said if "★2AIに聞くこと（待ち行列）" in x and "release_verdict.py --apply" in x
                          and "day=2026-12-07" in x and "machine_id=5089" in x]
                _rv_t.apply({"machine_id": "5089", "day": "2026-12-07", "decision": "UNDECIDED", "by": ["claude", "codex"],
                             "why": "機種ページが未定で名鑑も別の日付・延期とみられる"})
                _said.clear()
                fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan",
                              "identity_url": "https://p-town.dmm.com/machines/5089",
                              "calendar_day": "2026-12-07", "calendar_seen": _pend._today()})
                _asked_again = [x for x in _said if "★2AIに聞くこと（待ち行列）" in x]
                _rv_t.apply({"machine_id": "5089", "day": "2026-12-07", "decision": "CONFIRM", "by": ["claude", "codex"],
                             "why": "カレンダーとなな徹が同じ日付で導入日として正しい"})
                globals()["_log"] = _keep_lg
                _dm_fm._CALENDAR_DAYS.clear()
                fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan",
                              "identity_url": "https://p-town.dmm.com/machines/5089",
                              "calendar_day": "2026-12-07", "calendar_seen": _pend._today()})
                _hint = dict(_dm_fm._CALENDAR_DAYS)
                # ★前に受け取った日付を消さないまま、古い候補の晩を通す★（候補が空でも前の日付を消すこと・Codex review421）
                fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan",
                              "identity_url": "https://p-town.dmm.com/machines/5089",
                              "calendar_day": "2026-12-07", "calendar_seen": "2000-01-01"})
                _hint_old = dict(_dm_fm._CALENDAR_DAYS)
            finally:
                _dm_fm.fetch = _real_dm_fetch
                _dm_fm._CALENDAR_DAYS.clear()
                _dm_fm._CALENDAR_DAYS.update(_keep_cal)
                _rv_t.STORE = _keep_rv
                globals()["_log"] = _keep_lg
            t("★★新台の晩：2AIの判断が無いカレンダーの日付は渡さず、未定の印を付けて、食い違いを2AIへ問う★★（2026-12-20・運営者の判断「A」）",
              _hint_none == {} and _w_q.get("release_tbd") is True and len(_asked) == 1)
            t("　2AIが「未定」と決めたら聞き直さない", _asked_again == [])
            t("★★新台の晩：2AIが正しいと決めた、2日以内にカレンダーで見た日付を、機種ページを読む前に渡す★★（古い日付は渡さない）",
              _hint == {"5089": "2026-12-07"} and _hint_old == {})
            # ★★機種ページの日付で導入3日前を過ぎ、一度は試して記事にできていない機種は、その日付が正しいかを2AIへ問う★★（2026-12-21）
            _rv_t.STORE = os.path.join(_tmpdir, "release_verdicts_page.json")
            _said_p = []
            globals()["_log"] = lambda m: _said_p.append(str(m)) or True
            _g_pd = {"release_date": "2026-12-21"}
            try:
                _w_asked = {"name": "試験機", "runs": 1, "tries": 1, "release_checked": "2026-12-18"}
                _pd = [_ask_page_day(_w_asked, "5125", _g_pd, today="2026-12-18"),
                       _ask_page_day({"name": "試験機", "runs": 0, "tries": 3}, "5125", _g_pd, today="2026-12-18"),
                       _ask_page_day({"name": "試験機", "runs": 2}, "5125", _g_pd, today="2026-12-17"),
                       _ask_page_day({"name": "試験機", "runs": 2}, "5125", {"release_date": "2026-12"}, today="2026-12-20"),
                       _ask_page_day({"name": "試験機", "runs": "?"}, "5125", _g_pd, today="2026-12-18")]
                _pd_q = [x for x in _said_p if "★2AIに聞くこと（待ち行列）" in x and "機種ページは 2026-12-21" in x
                         and "machine_id=5125" in x and "day=2026-12-21" in x]
                _rv_t.apply({"machine_id": "5125", "day": "2026-12-21", "decision": "CONFIRM", "by": ["claude", "codex"],
                             "why": "機種ページの日付がメーカー公式と同じで今の導入日"}, today="2026-12-18")
                _pd_conf = _ask_page_day({"name": "試験機", "runs": 1}, "5125", _g_pd, today="2026-12-19")
                # ★★2AIが機種ページの日付を延期と記録した晩：記事づくりへ進まず、「未定」の印は付けず、機種ページの日付は残す★★（Codex review434 の3）
                def _pdu_fetch(_mid, get=None):
                    _e = _dm_fm.PageDayUndecided(_dm_fm.RELEASE_UNDECIDED_MARK + ": 機種ページは 2026-12-21 ですが、2AIが延期・未定と記録しています")
                    _e.heading, _e.page_day = "LB試験機X-300 （新台パチスロ）", "2026-12-21"
                    raise _e
                _dm_fm.fetch = _pdu_fetch
                _said_p.clear()
                _w_pdu = fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan", "release_day": "2026-12-21",
                                       "identity_url": "https://p-town.dmm.com/machines/5089", "page_undecided": True,
                                       "asked_page_day": "2026-12-21",
                                       "calendar_day": "2026-12-28", "calendar_seen": _pend._today()})
                _pdu_q = [x for x in _said_p if "★2AIに聞くこと（待ち行列）" in x and "導入カレンダーは 2026-12-28" in x
                          and "機種ページは 2026-12-21" in x and "day=2026-12-28" in x]
                # ★★聞いたあと、翌晩に機種ページを取れなくても答えを待ち続ける★★（Codex review435 の4）
                def _down_pd(_mid, get=None):
                    raise _dm_fm.MachineError("取得できません（HTTP 503）", observations={"http_status": 503})
                _dm_fm.fetch = _down_pd
                _w_aw = fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan", "asked_page_day": "2026-12-21",
                                      "identity_url": "https://p-town.dmm.com/machines/5089", "page_release": "2026-12-21"})
                _aw1 = _awaiting_page_day(_w_aw)
                _rv_t.apply({"machine_id": "5089", "day": "2026-12-21", "decision": "UNDECIDED", "by": ["claude", "codex"],
                             "why": "機種ページの日付は延期前のままでメーカー公式は翌年3月"})
                _aw2 = _awaiting_page_day(_w_aw)
                # ★★延期と記録した機種ページの日付が残っている行：取れない晩もカレンダーの新しい日付を問い、記事づくりは止める★★（Codex review436 の1・3）
                _said_p.clear()
                _w_hold = fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan", "page_release": "2026-12-21",
                                        "identity_url": "https://p-town.dmm.com/machines/5089",
                                        "calendar_day": "2026-12-24", "calendar_seen": _pend._today()})
                _hold_q = [x for x in _said_p if "★2AIに聞くこと（待ち行列）" in x and "導入カレンダーは 2026-12-24" in x
                           and "機種ページは 2026-12-21" in x]
                _held = [_page_day_held(_w_hold),
                         _page_day_held({"page_release": "2026-12-22", "identity_url": "https://p-town.dmm.com/machines/5089"})]
                _rv_t.apply({"machine_id": "5089", "day": "2026-12-24", "decision": "CONFIRM", "by": ["claude", "codex"],
                             "why": "カレンダーの新しい日付がメーカー公式と同じで今の導入日"})
                _held_cal = _page_day_held(_w_hold)
                _rel_cal = [_page_day_released(_w_hold),
                            _page_day_released(dict(_w_hold, page_undecided=True)),
                            _page_day_released(dict(_w_hold, calendar_day="2026-12-30"))]
                # ★★残っている機種ページの日付そのものを2AIが正しいと決め直したら、前の晩の「未定」を外す★★（Codex review438 の2）
                _rv_t.apply({"machine_id": "5089", "day": "2026-12-26", "decision": "CONFIRM", "by": ["claude", "codex"],
                             "why": "機種ページの日付がメーカー公式と同じで今の導入日"})
                _rel_same = [_page_day_released({"page_release": "2026-12-26", "release_tbd": True,
                                                 "identity_url": "https://p-town.dmm.com/machines/5089"}),
                             _page_day_released({"page_release": "2026-12-26", "release_tbd": True, "page_undecided": True,
                                                 "identity_url": "https://p-town.dmm.com/machines/5089"})]
                # ★★本人性確認で初めて近い日付が読めた晩も、材料集めの前に2AIへ問って止める★★（Codex review438 の1）
                _keep_vo, _keep_ga = globals()["verify_official"], globals()["gather"]
                _gathered = []
                try:
                    globals()["verify_official"] = lambda *a_, **k_: {
                        "problems": [], "release": "2026-12-23", "identity_name": "LB試験機X-300",
                        "identity_evidence": {"kind": "DMM_MACHINE_PAGE", "dmm_machine_id": "5089", "release": "2026-12-23"},
                        "page_read": {"dmm_machine_id": "5089", "release_date": "2026-12-23",
                                      "release_from_calendar": False, "page_day_overruled": ""}}
                    globals()["gather"] = lambda *a_, **k_: _gathered.append(1) or {"problems": []}
                    _said_p.clear()
                    _w_id = {"name": "LB試験機X-300", "runs": 2}
                    _r_id = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                    page_day_work=_w_id, page_day_runs=1)
                    _id_q = [x for x in _said_p if "★2AIに聞くこと（待ち行列）" in x and "day=2026-12-23" in x]
                    _w_id0 = {"name": "LB試験機X-300", "runs": 1}
                    _r_id0 = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                     page_day_work=_w_id0, page_day_runs=0)
                    _id_pr = _w_id.get("page_release")
                    _g_n = len(_gathered)
                    # ★★本人性確認で延期・未定と分かった晩は、材料集めの前で止めて待ち行列に残す★★（Codex review440 の1）
                    globals()["verify_official"] = lambda *a_, **k_: {
                        "problems": [f"{IDENTITY_FAILED} 導入日はまだ未定です"], "release": "",
                        "release_undecided": "2026-12-21", "page_read": {"dmm_machine_id": "5089"}}
                    _w_und = {"name": "LB試験機X-300", "runs": 2, "page_release": "2026-12-28", "release_day": "2026-12-28",
                              "asked_page_day": "2026-12-28"}
                    _r_und = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                     page_day_work=_w_und, page_day_runs=2)
                    _g_und = len(_gathered)
                    # ★★カレンダーの日付で読んだ晩は、延期と記録した機種ページの日付を待ち行列に残す★★（Codex review440 の2）
                    globals()["verify_official"] = lambda *a_, **k_: {
                        "problems": [], "release": "2026-12-24", "identity_name": "LB試験機X-300",
                        "identity_evidence": {"kind": "DMM_MACHINE_PAGE", "dmm_machine_id": "5089", "release": "2026-12-24",
                                              "release_from_calendar": True, "page_day_overruled": "2026-12-21"},
                        "page_read": {"dmm_machine_id": "5089", "release_date": "2026-12-24",
                                      "release_from_calendar": True, "page_day_overruled": "2026-12-21"}}
                    _w_ov2 = {"name": "LB試験機X-300", "runs": 2, "page_release": "2026-12-28", "page_undecided": True}
                    run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                            page_day_work=_w_ov2, page_day_runs=2)
                    # ★★本人性確認で新台の範囲外として落ちても、照合を通った日付は2AIへ問って待ち行列に残す★★（Codex review441 の1）
                    globals()["verify_official"] = lambda *a_, **k_: {
                        "problems": [f"{IDENTITY_FAILED} 登場年月が新台の範囲外です（2026-12-20）"], "release": "2026-12-20",
                        "page_read": {"dmm_machine_id": "5089", "release_date": "2026-12-20",
                                      "release_from_calendar": False, "page_day_overruled": ""}}
                    _w_oor = {"name": "LB試験機X-300", "runs": 1}
                    _r_oor = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                     page_day_work=_w_oor, page_day_runs=1)
                    _w_oor0 = {"name": "LB試験機X-300"}
                    _r_oor0 = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                      page_day_work=_w_oor0, page_day_runs=0)
                    # ★★本人性確認で延期と分かった晩も、カレンダーの新しい日付を2AIへ問う★★（Codex review441 の2）
                    globals()["verify_official"] = lambda *a_, **k_: {
                        "problems": [f"{IDENTITY_FAILED} 導入日はまだ未定です"], "release": "",
                        "release_undecided": "2026-12-21", "page_read": {"dmm_machine_id": "5089"}}
                    _said_p.clear()
                    _w_uc = {"name": "LB試験機X-300", "runs": 2, "page_release": "2026-12-28",
                             "calendar_day": "2026-12-30", "calendar_seen": _pend._today()}
                    run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                            page_day_work=_w_uc, page_day_runs=2)
                    _uc_q = [x for x in _said_p if "★2AIに聞くこと（待ち行列）" in x and "導入カレンダーは 2026-12-30" in x]
                    # ★★本人性確認で機種ページが年月だけに変わったら、古い日付を残さない★★（Codex review441 の3）
                    globals()["verify_official"] = lambda *a_, **k_: {
                        "problems": [], "release": "2027-03", "identity_name": "LB試験機X-300",
                        "identity_evidence": {"kind": "DMM_MACHINE_PAGE", "dmm_machine_id": "5089", "release": "2027-03"},
                        "page_read": {"dmm_machine_id": "5089", "release_date": "2027-03",
                                      "release_from_calendar": False, "page_day_overruled": ""}}
                    _w_mo = {"name": "LB試験機X-300", "runs": 2, "page_release": "2026-12-21", "release_day": "2026-12-21"}
                    run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                            page_day_work=_w_mo, page_day_runs=2)
                    _said_p.clear()
                    _w_mo2 = {"name": "LB試験機X-300", "runs": 2, "page_release": "2026-12-21", "release_day": "2026-12-21",
                              "calendar_day": "2027-03-02", "calendar_seen": _pend._today()}
                    _dm_fm.use_calendar_day("5089", "")
                    _keep_near = _rv_t.page_day_near
                    _rv_t.page_day_near = lambda d_, t_="": True
                    try:
                        run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                page_day_work=_w_mo2, page_day_runs=2)
                    finally:
                        _rv_t.page_day_near = _keep_near
                    _mo_q = [x for x in _said_p if "★2AIに聞くこと（待ち行列）" in x and "機種ページは 2027-03 まで（日付なし）" in x
                             and "day=2027-03-02" in x]
                    # ★★年月までの機種ページ＋新台の範囲外：カレンダーの日付を聞いた晩は永久に止めない★★（Codex review443 の2）
                    globals()["verify_official"] = lambda *a_, **k_: {
                        "problems": [f"{IDENTITY_FAILED} 登場年月が新台の範囲外です（2026-10）"], "release": "2026-10",
                        "page_read": {"dmm_machine_id": "5089", "release_date": "2026-10",
                                      "release_from_calendar": False, "page_day_overruled": ""}}
                    _w_mo3 = {"name": "LB試験機X-300", "runs": 2, "calendar_day": "2026-12-27", "calendar_seen": _pend._today()}
                    _rv_t.page_day_near = lambda d_, t_="": True
                    _said_p.clear()
                    try:
                        _r_mo3 = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                         page_day_work=_w_mo3, page_day_runs=2)
                    finally:
                        _rv_t.page_day_near = _keep_near
                    # ★★年月までの機種ページ＋範囲外：カレンダーの日付が遠くても、2AIの判断が無ければ外さずに待つ★★（代役 review445）
                    _w_mo4 = {"name": "LB試験機X-300", "runs": 2, "calendar_day": "2027-01-15", "calendar_seen": _pend._today()}
                    _said_p.clear()
                    _r_mo4 = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                     page_day_work=_w_mo4, page_day_runs=2)
                    _mo4_q = [x for x in _said_p if "★2AIに聞くこと（待ち行列）" in x]
                    # ★範囲外の先の月（同じ月のカレンダーの日付・遠い）も外さずに待つ★
                    _keep_vo_far = globals()["verify_official"]
                    globals()["verify_official"] = lambda *a_, **k_: {
                        "problems": [f"{IDENTITY_FAILED} 登場年月が新台の範囲外です（2027-06）"], "release": "2027-06",
                        "page_read": {"dmm_machine_id": "5089", "release_date": "2027-06",
                                      "release_from_calendar": False, "page_day_overruled": ""}}
                    _w_mo4b = {"name": "LB試験機X-300", "runs": 2, "calendar_day": "2027-06-10", "calendar_seen": _pend._today()}
                    _r_mo4b = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                      page_day_work=_w_mo4b, page_day_runs=2)
                    globals()["verify_official"] = _keep_vo_far
                    # （対照）カレンダーの日付が無ければ保留しない
                    _r_mo5 = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                     page_day_work={"name": "LB試験機X-300", "runs": 2}, page_day_runs=2)
                    # ★別の月の日付への CONFIRM でも、判断したときの年月が違えば効かない＝聞き直す★
                    _rv_t.apply({"machine_id": "5089", "day": "2026-12-27", "decision": "CONFIRM", "by": ["claude", "codex"],
                                 "why": "カレンダーの日付がメーカー公式と同じで今の導入日", "page_month": "2026-11"})
                    _rv_t.page_day_near = lambda d_, t_="": True
                    _said_p.clear()
                    try:
                        _w_mo6 = {"name": "LB試験機X-300", "runs": 2, "calendar_day": "2026-12-27", "calendar_seen": _pend._today()}
                        _r_mo6 = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                         page_day_work=_w_mo6, page_day_runs=2)
                    finally:
                        _rv_t.page_day_near = _keep_near
                    _mo6_q = [x for x in _said_p if "★2AIに聞くこと（待ち行列）" in x and "page_month=2026-10" in x]
                    # ★取れない晩も、年月までの機種ページ＋2AIが延期と決めたカレンダーの日付なら止める★
                    _rv_t.apply({"machine_id": "5089", "day": "2026-12-28", "decision": "UNDECIDED", "by": ["claude", "codex"],
                                 "why": "延期のお知らせがありカレンダーの日付はまだ決まっていない"})
                    _held_mo = _page_day_held({"page_release": "2026-12", "identity_url": "https://p-town.dmm.com/machines/5089",
                                               "calendar_day": "2026-12-28", "calendar_seen": _pend._today()})
                    _held_mo2 = _page_day_held({"page_release": "2026-10", "identity_url": "https://p-town.dmm.com/machines/5089",
                                                "calendar_day": "2026-12-28", "calendar_seen": _pend._today()})
                    _held_mo0 = _page_day_held({"page_release": "2026-10", "identity_url": "https://p-town.dmm.com/machines/5089",
                                                "calendar_day": "2026-12-27", "calendar_seen": _pend._today()})
                    # ★延期と記録した機種ページの日付の道も、効かない CONFIRM（年月だったときの判断）なら聞き直す★（代役 review447）
                    _rv_t.apply({"machine_id": "5089", "day": "2027-02-10", "decision": "CONFIRM", "by": ["claude", "codex"],
                                 "why": "カレンダーの日付がメーカー公式と同じで今の導入日", "page_month": "2027-02"})
                    _said_p.clear()
                    _absorb_undecided({"name": "LB試験機X-300"}, "5089", "2027-01-30", "2027-02-10")
                    _uq = [x for x in _said_p if "★2AIに聞くこと（待ち行列）" in x and "2027-02-10" in x]
                    # ★月が替わっても、月末まで載っていた先月のカレンダーの日付は夜も使う（番兵と同じ1か所）★（代役 review448）
                    _cd_roll = calendar_day({"calendar_day": "2026-12-28", "calendar_seen": "2026-12-30"}, "2027-01-02")
                    _cd_gone = calendar_day({"calendar_day": "2026-12-28", "calendar_seen": "2026-12-20"}, "2027-01-02")
                    # ★★範囲内でも、別の月のカレンダーの日付を聞いた晩は待つ・同じ月なら進める★★（代役 review446）
                    globals()["verify_official"] = lambda *a_, **k_: {
                        "problems": [], "release": "2026-12", "identity_name": "LB試験機X-300",
                        "identity_evidence": {"kind": "DMM_MACHINE_PAGE", "dmm_machine_id": "5089", "release": "2026-12"},
                        "page_read": {"dmm_machine_id": "5089", "release_date": "2026-12",
                                      "release_from_calendar": False, "page_day_overruled": ""}}
                    _rv_t.page_day_near = lambda d_, t_="": True
                    try:
                        _r_inr = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                         page_day_work={"name": "LB試験機X-300", "runs": 2, "calendar_day": "2027-01-05",
                                                        "calendar_seen": _pend._today()}, page_day_runs=2)
                        _r_inr2 = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                          page_day_work={"name": "LB試験機X-300", "runs": 2, "calendar_day": "2026-12-26",
                                                         "calendar_seen": _pend._today()}, page_day_runs=2)
                    finally:
                        _rv_t.page_day_near = _keep_near
                    # ★★導入3日前より先の範囲外の日付は保留しない（毎晩保留が続かない）★★（Codex review443 の3）
                    globals()["verify_official"] = lambda *a_, **k_: {
                        "problems": [f"{IDENTITY_FAILED} 登場年月が新台の範囲外です（2099-07-05）"], "release": "2099-07-05",
                        "page_read": {"dmm_machine_id": "5089", "release_date": "2099-07-05",
                                      "release_from_calendar": False, "page_day_overruled": ""}}
                    _r_far = run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                                     page_day_work={"name": "LB試験機X-300"}, page_day_runs=0)
                    globals()["verify_official"] = lambda *a_, **k_: {
                        "problems": [f"{IDENTITY_FAILED} 機種名が機種ページと合いません"], "release": "2026-12-23",
                        "identity_evidence": {"kind": "DMM_MACHINE_PAGE", "dmm_machine_id": "5089", "release": "2026-12-23"}}
                    _w_idng = {"name": "LB試験機X-300", "runs": 2, "page_release": "2026-12-28"}
                    run_one("LB試験機X-300", "https://p-town.dmm.com/machines/5089", "seiryu_japan", "2026-12",
                            page_day_work=_w_idng, page_day_runs=2)
                finally:
                    globals()["verify_official"], globals()["gather"] = _keep_vo, _keep_ga
                # ★★初めて聞くべき晩に機種ページを取れなくても、前に見た日付で聞いて待つ★★（Codex review437 の1）
                _dm_fm.fetch = _down_pd
                _said_p.clear()
                _w_first = fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan", "page_release": "2026-12-23",
                                         "runs": 1, "identity_url": "https://p-town.dmm.com/machines/5089"})
                _first_q = [x for x in _said_p if "★2AIに聞くこと（待ち行列）" in x and "前に機種ページで見た日付" in x
                            and "day=2026-12-23" in x]
                # ★★前に見た機種ページが年月までなら、取れない晩もカレンダーの近い日付を問う★★（Codex review443 の1）
                _said_p.clear()
                fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan", "page_release": "2026-12", "runs": 2,
                              "identity_url": "https://p-town.dmm.com/machines/5089",
                              "calendar_day": "2026-12-23", "calendar_seen": _pend._today()})
                _down_mo_q = [x for x in _said_p if "★2AIに聞くこと（待ち行列）" in x and "前に見たときは 2026-12 まで（日付なし）" in x
                              and "day=2026-12-23" in x and "取れず" in x]
                # ★★機種ページが本当に「未定」に変わった晩は、聞いた印を外す★★（Codex review436 の4）
                _dm_fm.fetch = _tbd
                _w_tbd_ask = fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan", "asked_page_day": "2026-12-21",
                                           "identity_url": "https://p-town.dmm.com/machines/5089"})
                # ★★延期と記録した機種ページの日付の代わりにカレンダーの日付で読んだ晩：「未定」の印を付けず、機種ページの日付を残す★★（Codex review435 の2）
                def _ovr_fetch(_mid, get=None):
                    return {"heading": "LB試験機X-300 （新台パチスロ）", "maker": "清龍ジャパン", "model_code": "",
                            "release_date": "2026-12-28", "release_from_calendar": True,
                            "page_day_overruled": "2026-12-21", "url": "https://p-town.dmm.com/machines/5089"}
                _dm_fm.fetch = _ovr_fetch
                _w_ovr = fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan", "page_undecided": True,
                                       "identity_url": "https://p-town.dmm.com/machines/5089", "asked_page_day": "2026-12-21"})
                # ★配線＝機種ページで日付を確かめた晩に呼ばれる★（取れた・名前が合った後）
                _src_fm = __import__("inspect").getsource(_fill_missing_dmm)
            finally:
                _dm_fm.fetch = _real_dm_fetch
                _rv_t.STORE = _keep_rv
                globals()["_log"] = _keep_lg
            t("★★機種ページの日付で導入3日前を過ぎ、一度は記事づくりを試した（runs）機種だけ、その日付が正しいかを2AIへ問う★★（2026-12-21・Codex review434 の5）",
              _pd == [True, False, False, False, False] and len(_pd_q) == 1)
            t("★★聞いたら、答えが来るまで待つ印を残し、その晩は「導入日を確かめた」としない★★（Codex review435 の4・5）",
              _w_asked.get("asked_page_day") == "2026-12-21" and "release_checked" not in _w_asked)
            t("　2AIが決めた日付には聞き直さない", _pd_conf is False)
            t("★★2AIが延期と記録した機種ページの日付：記事づくりへ進まず（release_tbd）、「未定」の印を外し、機種ページの日付は残す★★（Codex review434 の3）",
              _w_pdu.get("release_tbd") is True and "page_undecided" not in _w_pdu
              and _w_pdu.get("page_release") == "2026-12-21" and "release_day" not in _w_pdu
              and "asked_page_day" not in _w_pdu)
            t("★★そのときカレンダーに別の新しい日付があり判断が無ければ、その日付を2AIへ問う★★（Codex review435 の1）", len(_pdu_q) == 1)
            t("★★答えが無いうちは、機種ページを取れない晩も待ち続け、答えが付いたら印を外す★★（Codex review435 の4）",
              _aw1 is True and _aw2 is False and "asked_page_day" not in _w_aw)
            t("★★延期と記録した機種ページの日付が残る行は、取れない晩もカレンダーの新しい日付を2AIへ問う★★（Codex review436 の1）",
              len(_hold_q) == 1)
            t("★★延期と記録した機種ページの日付では記事づくりへ進まない（取れない晩・発見が印を外した晩も）★★（Codex review436 の3）",
              _held == [True, False])
            t("　（対照）2AIが正しいと決めた別のカレンダーの日付があれば止めない", _held_cal is False)
            t("★★延期と記録した機種ページの日付で付いた「未定」は、2AIが正しいと決めた別のカレンダーの日付があれば外す★★（Codex review437 の2）",
              _rel_cal == [True, False, False])
            t("★★残っている機種ページの日付を2AIが正しいと決め直したら、前の晩の「未定」を外す（機種ページが「未定」の行は除く）★★（Codex review438 の2）",
              _rel_same == [True, False])
            t("★★本人性確認で初めて近い機種ページの日付が読めた晩も、材料集めの前に2AIへ問って止め、聞いた印を付ける★★（Codex review438 の1）",
              any("RELEASE_ASK_2AI" in b_ for b_ in _r_id.get("blocked") or []) and _w_id.get("asked_page_day") == "2026-12-23"
              and len(_id_q) == 1 and _blocker_code(_r_id) == "RELEASE_ASK_2AI")
            t("　本人性確認で読めた機種ページの日付を待ち行列にも残す（番兵がその日付で照会する・Codex review439 の3）",
              _id_pr == "2026-12-23" and _w_id0.get("page_release") == "2026-12-23")
            t("★★本人性確認で延期・未定と分かった晩は、材料集めの前で止め、「未定」の印と機種ページの日付を待ち行列に残す★★（Codex review440 の1）",
              _blocker_code(_r_und) == "RELEASE_TBD" and _g_und == _g_n and _w_und.get("release_tbd") is True
              and _w_und.get("page_release") == "2026-12-21" and "release_day" not in _w_und and "asked_page_day" not in _w_und)
            t("★★本人性確認でカレンダーの日付で読んだ晩も、延期と記録した機種ページの日付を残し「未定」の印を外す★★（Codex review440 の2）",
              _w_ov2.get("page_release") == "2026-12-21" and "page_undecided" not in _w_ov2)
            t("★★本人性確認で新台の範囲外として落ちても、照合を通った近い日付は2AIへ問い、永久停止の判定へ入らない★★（Codex review441 の1）",
              _blocker_code(_r_oor) == "RELEASE_ASK_2AI" and _w_oor.get("asked_page_day") == "2026-12-20"
              and _w_oor.get("page_release") == "2026-12-20")
            t("★★初めての晩に新台の範囲外の日付が読めたら、永久に止めず翌晩に聞く（RELEASE_HOLD）★★（Codex review442 の1）",
              _blocker_code(_r_oor0) == "RELEASE_HOLD" and "asked_page_day" not in _w_oor0
              and _w_oor0.get("page_release") == "2026-12-20")
            t("★★機種ページが年月までで、カレンダーに近い日付があり判断が無ければ2AIへ問う★★（Codex review442 の2）",
              len(_mo_q) == 1)
            t("★★年月までの機種ページ＋新台の範囲外でも、カレンダーの日付を聞いた晩は永久に止めず、60日の打ち切りにも当てない★★（Codex review443 の2・444 の2）",
              _blocker_code(_r_mo3) in ("RELEASE_HOLD", "RELEASE_ASK_2AI") and "release_checked" not in _w_mo3
              and any("答えを待ちます" in b_ for b_ in _r_mo3.get("blocked") or []))
            t("★★年月までの機種ページ＋範囲外で、カレンダーの日付が遠くても外さない（別の月ならすぐ聞いて待つ・同じ月なら導入3日前まで保留）・"
              "60日の打ち切りに当てない・カレンダーの日付が無ければ保留しない★★（代役 review445・447）",
              _blocker_code(_r_mo4) == "RELEASE_ASK_2AI" and len(_mo4_q) == 1 and "release_checked" not in _w_mo4
              and _blocker_code(_r_mo4b) == "RELEASE_HOLD" and "release_checked" not in _w_mo4b
              and any("確かめるまで待ちます" in b_ for b_ in _r_mo4b.get("blocked") or [])
              and _blocker_code(_r_mo5) != "RELEASE_HOLD")
            t("★★判断したときの機種ページの年月が今と違う CONFIRM は効かせず、page_month つきで聞き直して待つ★★（代役 review445）",
              _blocker_code(_r_mo6) in ("RELEASE_HOLD", "RELEASE_ASK_2AI") and len(_mo6_q) == 1)
            t("★★年月までの機種ページ（範囲内）で別の月のカレンダーの日付を聞いた晩は答えを待つ・同じ月なら待たない★★（代役 review446）",
              _blocker_code(_r_inr) == "RELEASE_ASK_2AI" and _blocker_code(_r_inr2) != "RELEASE_ASK_2AI")
            t("★★年月までの機種ページで、2AIが延期と決めたカレンダーの日付なら（別の月でも）取れない晩も止める（判断の効かない日付では止めない）★★（代役 review445・450）",
              _held_mo is True and _held_mo0 is False and _held_mo2 is True)
            t("★★延期と記録した機種ページの日付の道でも、年月だったときの CONFIRM は効かないので聞き直す★★（代役 review447）",
              len(_uq) == 1)
            t("★★月が替わっても、月末まで載っていた先月のカレンダーの日付は夜も使う・途中で消えた日付は使わない★★（代役 review448）",
              _cd_roll == "2026-12-28" and _cd_gone == "")
            t("★★延期で新台の範囲より先へずれた日付は、問わずに範囲に入るまで保留する（永久に外さない）★★（Codex review443 の3・代役 review447）",
              _blocker_code(_r_far) == "RELEASE_HOLD"
              and any("範囲に入るまで待ちます" in b_ for b_ in _r_far.get("blocked") or []))
            t("★★本人性確認で延期と分かった晩も、カレンダーの新しい日付を2AIへ問う★★（Codex review441 の2）",
              len(_uc_q) == 1 and _w_uc.get("release_tbd") is True)
            t("★★本人性確認で機種ページが年月だけに変わったら、古い日付を残さない★★（Codex review441 の3）",
              _w_mo.get("page_release") == "2027-03" and "release_day" not in _w_mo)
            t("　（対照）本人性確認が通らなかったときは、その日付を残さず聞かない",
              _w_idng.get("page_release") == "2026-12-28" and "asked_page_day" not in _w_idng)
            t("　回数は今晩増やす前の値で決める（まだ一度も試していない機種には聞かずに進む）",
              not any("RELEASE_ASK_2AI" in b_ for b_ in _r_id0.get("blocked") or []) and "asked_page_day" not in _w_id0
              and _g_n == 1)
            t("★★前に見た機種ページが年月までなら、取れない晩もカレンダーの近い日付を2AIへ問う★★（Codex review443 の1）",
              len(_down_mo_q) == 1)
            t("★★初めて聞くべき晩に機種ページを取れなくても、前に見た日付で2AIへ問い、答えを待つ★★（Codex review437 の1）",
              len(_first_q) == 1 and _w_first.get("asked_page_day") == "2026-12-23" and _awaiting_page_day(_w_first))
            t("　機種ページが本当に「未定」に変わった晩は、聞いた印を外す（Codex review436 の4）",
              "asked_page_day" not in _w_tbd_ask and _w_tbd_ask.get("release_tbd") is True)
            t("★★カレンダーの日付で読んだ晩も、延期と記録した機種ページの日付を残し「未定」の印を付けない★★（Codex review435 の2）",
              _w_ovr.get("page_release") == "2026-12-21" and "page_undecided" not in _w_ovr
              and "asked_page_day" not in _w_ovr)
            _src_main_pd = __import__("inspect").getsource(main)
            t("　（配線）夜の処理が、増やす前の回数（新しい行は0）と待ち行列の行を本人性確認へ渡す（Codex review439 の2）",
              "page_day_work=work, page_day_runs=_runs_before" in _src_main_pd
              and "_runs_before = work.get(\"runs\") or 0\n" in _src_main_pd
              and _src_main_pd.index("_runs_before = work.get(\"runs\") or 0") < _src_main_pd.index("_pend.mark_tried(pend, work[\"queue_id\"])\n"))
            t("　（配線）2AIの答えを待つ機種は、永久に止める判定より前で次へ進む（Codex review439 の1）",
              "if _blocker_code(res) in (\"RELEASE_ASK_2AI\", \"RELEASE_TBD\", \"RELEASE_HOLD\"):\n            continue" in _src_main_pd
              and _src_main_pd.index("if _blocker_code(res) in (\"RELEASE_ASK_2AI\", \"RELEASE_TBD\", \"RELEASE_HOLD\"):")
              < _src_main_pd.index("if res.get(\"blocked\") and not retry_later(res[\"problems\"]):")
              and _src_main_pd.index("_pend.mark_blocked(pend, work.get(\"queue_id\", \"\"),")
              < _src_main_pd.index("if _blocker_code(res) in (\"RELEASE_ASK_2AI\", \"RELEASE_TBD\", \"RELEASE_HOLD\"):"))
            t("　（配線）夜の処理が「未定」で止める前に、確かめ済みのカレンダーの日付で印を外す",
              "if work.get(\"release_tbd\") and _page_day_released(work):" in _src_main_pd
              and _src_main_pd.index("if work.get(\"release_tbd\") and _page_day_released(work):")
              < _src_main_pd.index("_log(f\"  導入日が未定なので今晩は進めません"))
            t("　（配線）夜の処理が、答えを待っている機種を記事づくりへ進めない（見直しのあと・未定の判定の隣）",
              "if _awaiting_page_day(work) or _page_day_held(work):" in _src_main_pd
              and _src_main_pd.index("work = fill_missing(work)") < _src_main_pd.index("if _awaiting_page_day(work) or _page_day_held(work):")
              < _src_main_pd.index("_log(f\"試す: {work['name']}"))
            _src_apr = __import__("inspect").getsource(_absorb_page_read)
            _src_ro = __import__("inspect").getsource(run_one)
            t("　（配線）機種ページの日付を控えたところで問いを出す（見直しは名前の照合のあと・本人性確認は材料集めの前）",
              "_pend.note_page_date(work, got.get(\"release_date\") or \"\")" in _src_apr
              and "_ask_page_day(work, mid, got, runs=runs)" in _src_apr
              and _src_apr.index("_pend.note_page_date(work") < _src_apr.index("_ask_page_day(work, mid, got, runs=runs)")
              and "_absorb_page_read(work, mid, got)" in _src_fm
              and _src_fm.index("if not ok:") < _src_fm.index("_absorb_page_read(work, mid, got)")
              and "_absorb_page_read(page_day_work, _mid_pd, _pr_pd, runs=page_day_runs)" in _src_ro
              and _src_ro.index("_absorb_page_read(page_day_work") < _src_ro.index("got = gather(name, maker"))

            def _fake_month(rows_by):
                def f(y, m):
                    if (y, m) == ("x", "x"):
                        raise RuntimeError
                    v = rows_by.get((y, m))
                    if isinstance(v, Exception):
                        raise v
                    return v or []
                return f
            _clk = [calendar_lookup("5118", "2026-12-07", _fake_month({(2026, 12): [{"id": "5118", "release_date": "2026-12-07"}]})),
                   calendar_lookup("5118", "2026-12-07", _fake_month({(2027, 2): [{"id": "5118", "release_date": "2027-02-01"}]})),
                   calendar_lookup("5118", "2026-12-07", _fake_month({})),
                   calendar_lookup("5118", "2026-12-07", _fake_month({(2027, 1): RuntimeError("x"),
                                                                      (2026, 12): [{"id": "5118", "release_date": "2026-12-07"}]})),
                   calendar_lookup("5118", "2026-12-07", _fake_month({(2026, 12): [{"id": "5118", "release_date": "2026-12-07"}],
                                                                      (2027, 1): [{"id": "5118", "release_date": "2027-01-11"}]})),
                   calendar_lookup("5118", "2026-11-30", _fake_month({(2027, 3): [{"id": "5118", "release_date": "2027-03-01"}]}))]
            t("★★育成：カレンダーで導入日を探し直す（延期した月にも追いつく・読めない月や2つの日があれば使わない・4か月まで）★★",
              _clk == ["2026-12-07", "2027-02-01", "", "", "", ""])
            _dm_fm.fetch = lambda mid, get=None: {
                "id": mid, "heading": "LB試験機X-300 （新台スマスロ）パチスロ｜天井",
                "maker": "清龍ジャパン", "release_date": "2026-11",
                "model_code": "", "has_model_code": False,
                "url": f"https://p-town.dmm.com/machines/{mid}"}
            try:
                _w_back = fill_missing(dict(_w_day))

                def _tbd2(mid, get=None):
                    _e2 = _dm_fm.ReleaseUndecided("導入開始日は未定です: 未定")
                    _e2.heading = "LB試験機X-300 （新台スマスロ）パチスロ｜天井"
                    raise _e2
                _dm_fm.fetch = _tbd2
                _w_tbd2 = fill_missing(dict(_w_day))
            finally:
                _dm_fm.fetch = _real_dm_fetch
            t("★★DMMの日付が日から月へ戻ったら、古い日を捨てる★★（Codex review200）",
              "release_day" not in _w_back and _w_back.get("release") == "2026-11")
            t("★★未定になったら、古い日を捨てる★★",
              "release_day" not in _w_tbd2 and _w_tbd2.get("release_tbd") is True)
            _src_main = inspect.getsource(main)
            t("★★未定の機種は、記事づくり（run_one）へ進まない★★（Codex review200）",
              "if work.get(\"release_tbd\"):" in _src_main
              and _src_main.index("if work.get(\"release_tbd\"):")
              < _src_main.index("res = run_one(work[\"name\"]")
              and _src_main.index("if work.get(\"_name_conflict\"):")
              < _src_main.index("if work.get(\"release_tbd\"):"))
            t("★★打ち切る候補は、その場でDMMを取り直してから決める★★（review202）",
              "fill_missing(_cand)" in _src_main
              and _src_main.index("fill_missing(_cand)")
              < _src_main.index("_pend.give_up(pend)"))
            t("★★取れた晩は、名前の照合より先に未定の印を外す★★"
              "（名前が食い違った機種が古い未定の印で黙って待ち続けた・review201）",
              (lambda w: "release_tbd" not in w and w.get("_name_conflict"))(
                  (lambda: (setattr(_dm_fm, "fetch", lambda mid, get=None: {
                      "id": mid, "heading": "まったく別の機種 （新台スマスロ）パチスロ｜天井",
                      "maker": "清龍ジャパン", "release_date": "2026-10-19",
                      "model_code": "", "has_model_code": False,
                      "url": f"https://p-town.dmm.com/machines/{mid}"}),
                      fill_missing({"name": "LB試験機X-300", "maker": "seiryu_japan",
                                    "identity_url": "https://p-town.dmm.com/machines/5089",
                                    "release": "2026-10", "release_tbd": True}))[1])()))
            _dm_fm.fetch = _real_dm_fetch
            t("★★規格を読めない公式名では型式を採用しない★★"
              "（照合を飛ばすと同名旧機種の型式・材料で新台を書けた・Codex39回目）",
              "規格（L/S）が公式名" in inspect.getsource(gather))
            t("★★公開前の照合でも soft 404（題がエラー文）を待つ★★（Codex39回目）",
              "題がエラー文です" in inspect.getsource(verify_official))
            t("★★メーカー違いの名鑑は材料・転載照合からも外す★★"
              "（型式の票からしか外れず材料に復活できた・Codex41回目）",
              "材料からも除外" in inspect.getsource(gather))
            # ★★材料の採否を、実際の呼び出しで確かめる★★
            #   （2026-08-17・依頼225のCodex指摘4）
            #   前は「ソースにこの文字があるか」だけを見ていたので、
            #   **旧仕様の名前が残っていれば通って**しまった。
            # ★★本体の関数をそのまま呼ぶ★★（2026-08-17・Codex依頼228の指摘1）
            #   ★式を写さない・式を抜き出さない・本体を呼ぶ★
            _U = "https://a.example/1"

            def _pick(reason, identity_ok=True, cached=None, codes=None):
                """★本体の判定関数を通して採否を見る★（通信しない）"""
                _cd = (codes if codes is not None
                       else ([reason.split("（")[0]]
                             if reason and reason != "OK" else []))
                looks = [{"url": _U, "reason": reason,
                          "identity_ok": identity_ok, "reason_codes": _cd,
                          "observed_maker": "平和"},
                         {"url": "https://b.example/2", "reason": "",
                          "identity_ok": True, "reason_codes": [],
                          "observed_maker": "平和"}]
                dec = maker_material_decision(
                    looks, "dmm_5086", "olympia_estate",
                    verdict_of=lambda *a, **k: cached,
                    machine_name="L試験機", release_date="2026-10-05")
                return (_U not in dec["bad"], dec)

            # ★★メーカー欄は採否を決めない★★（2026-09-17・運営者の指示）
            #   ＞ もうさ、機械的に見るのやめたら？
            #   ★直す前★＝MISMATCH と UNKNOWN は★2AIに聞かずに黙って外して★
            #   いた。DMM「アデリオン」／名鑑「エンターライズ」というだけで
            #   中身を持つ唯一のページが捨てられ、モンハンライズが8晩止まった。
            # ★★メーカー欄の食い違いは、機械が拒否も採用もしない★★
            #   （2026-09-17・Codexの指摘）＝観測しているのだから2AIへ渡す。
            #   ★直す前★＝題の検査に通った時点で identity_ok が真になり、
            #   そのあとメーカー欄が別の社だと分かっても真のままだったので、
            #   ★食い違いを見つけているのに黙って採用していた★。
            t("★★メーカー欄が別の社に見えたら、2AIへ回す★★"
              "（★機械では拒否しない／黙って採用もしない★）",
              not _pick("DIRECTORY_MAKER_MISMATCH（別の社）")[0]
              and len(_pick("DIRECTORY_MAKER_MISMATCH（別の社）")[1]
                      ["questions"]) == 1)
            t("★★どの社か分からないときも、2AIへ回す★★",
              len(_pick("DIRECTORY_MAKER_UNRESOLVED（解決できません）")[1]
                  ["questions"]) == 1)
            t("　2AIが「使う」と決めてあれば、そのまま使う",
              _pick("DIRECTORY_MAKER_MISMATCH（別の社）",
                    cached="ACCEPT_MATERIAL")[0])
            t("★★控えで『使わない』と決めてあれば、必ず材料から外す★★"
              "（★2AIが決めた除外は、見え方が変わっても消えない★）",
              not _pick("OK", cached="REJECT_MATERIAL")[0])
            t("★★機械が何か見つけたページは、2AIが決めるまで使わない★★",
              not _pick("", identity_ok=False)[0])
            t("　（対照）2AIが「使う」と決めてあれば使う",
              _pick("", identity_ok=False, cached="ACCEPT_MATERIAL")[0])
            # ★★本物の同定器から採否まで通す★★（2026-09-17・Codexの指摘3）
            #   ★手で符丁を付けた試験だけだと★＝同定器が
            #   「メーカー欄が別の社だ」と観測しながら符丁を付け忘れる退行が
            #   起きても、両方の試験が通ってしまう。
            #   ★本物の lookup を呼んで、そのまま採否へ渡す★
            _E2E_MN = "L試験機"
            _E2E_URL = "https://chonborista.com/slot/l-test/1/"
            _E2E_PG = ("<title>L試験機 スロット 新台 天井 解析 | ちょんぼりすた</title>"
                       '<a class="rating-btn">みんなの評価 (平均0)</a>'
                       '<div id="hyouka">星</div>'
                       '<ul class="commentlist"><li>投稿</li></ul>'
                       f'<div id="entry"><div>機種名 {_E2E_MN}</div>'
                       "<div>メーカー 別の会社XYZ</div>"
                       "<div>導入日 2026年10月5日</div></div>")
            _e2e_pg = _fp.FetchedPage(_E2E_URL, _E2E_URL, _E2E_PG)
            _keep_lk = _mc.lookup
            _mc.lookup = real_lookup
            try:
                _e2e_look = _mc.lookup(_E2E_URL, _E2E_MN,
                                       expected_maker="olympia_estate",
                                       page=_e2e_pg)
            finally:
                _mc.lookup = _keep_lk
            _e2e_dec = maker_material_decision(
                [_e2e_look], "dmm_5086", "olympia_estate",
                verdict_of=lambda *a, **k: None,
                machine_name=_E2E_MN, release_date="2026-10-05",
                pages={_E2E_URL: _e2e_pg})
            t("★★本物の同定器が見つけた食い違いが、採否まで届く★★"
              "（★手で符丁を付けた試験だけだと、符丁を付け忘れる退行を"
              "見逃す★＝Codexの指摘3）",
              _E2E_URL not in _e2e_dec["accepted"]
              and len(_e2e_dec["questions"]) == 1)
            t("　（対照）同定器が何も見つけなければ、そのまま使う",
              "https://chonborista.com/slot/l-test/2/" in maker_material_decision(
                  [{"url": "https://chonborista.com/slot/l-test/2/",
                    "identity_ok": True, "reason": "OK", "reason_codes": [],
                    "maker_check": {"state": "MATCH"}}],
                  "dmm_5086", "olympia_estate", verdict_of=lambda *a, **k: None,
                  machine_name=_E2E_MN, release_date="2026-10-05")["accepted"])

            t("★★機械が何か見つけたら、必ず2AIへの問いにする★★"
              "（★直す前は落ち方の種類ごとに、聞くか黙って外すかを"
              "機械が決めていた★）",
              len(_pick("", identity_ok=False)[1]["questions"]) == 1)
            t("　（対照）何も落ちていないページは、問いにしない"
              "（毎晩ぜんぶ聞きに行くと、締切のある夜のタスクが終わらない）",
              len(_pick("OK")[1]["questions"]) == 0)
            t("★★控えで通したページは、記録として残る★★"
              "（あとから『どの材料が例外で入ったか』を追えるように）",
              _pick("", identity_ok=False,
                    cached="ACCEPT_MATERIAL")[1]["relation_checks"][0]
              .get("verdict") == "ACCEPT_MATERIAL")
            # ★採用の記録が残るか★（2026-08-17・Codex依頼228の指摘7）
            import tempfile as _tf
            with _tf.TemporaryDirectory() as _td:
                _p = write_maker_relation_record(
                    "dmm_5086", "L試験機",
                    _pick("", identity_ok=False,
                          cached="ACCEPT_MATERIAL")[1]["relation_checks"],
                    base=_td)
                _txt = (io.open(_p, encoding="utf-8").read() if _p else "")
            t("★★控えで通した材料は、判断記録に残る★★"
              "（前は実行の戻り値とログにしかなく、あとから由来を追えなかった）",
              bool(_p) and "ACCEPT_MATERIAL" in _txt
              and "https://a.example/1" in _txt)
            t("　採用が無ければ記録も作らない（空のファイルを増やさない）",
              write_maker_relation_record("dmm_5086", "L試験機", []) == "")
            t("★★3件目の名鑑が落ちても、正常な2票を巻き込まない★★"
              "（取得失敗の名鑑だけを票・材料から外す・Codex53回目）",
              "転載照合で取得できず・票と材料から除外"
              in inspect.getsource(gather)
              and "failed" in inspect.getsource(gather))
            # ★実際に呼んで数える★（2026-08-12・依頼160のP1-6）
            #   以前は本文に文字列があるかしか見ていなかったので、
            #   数える対象を増やし忘れても試験は通った。
            _only_model = {"adopted": {"model_code": "L試験機"}}
            _mods = {}
            # ★数える対象は定数から取る★（2026-08-13・台帳#344）
            #   ここに列挙を書き写していたので、MODULE_FIELDS を増やしても
            #   試験は素通りした（実際 gameplays を足したとき気づけなかった）。
            for _k in MODULE_FIELDS:
                _mods[_k] = usable_material(
                    {"adopted": {"model_code": "L試験機"},
                     _k: {"adopted": [{"x": 1}]}})
            # ★2AIで決まらなければメールで知らせる★（2026-08-12・運営者決定）
            #   台帳へ載せる＝翌朝のまとめメールで届く。
            #   ★載せられなくても公開は止めない★（ログには必ず残す）
            _asked = []
            _keep_ledger_fn = globals()["_record_issue"]
            globals()["_record_issue"] = lambda *a: (_asked.append(a), True)[1]
            try:
                _record_question("zzz", "試験機", "天井はどれですか")
                _ok_call = (len(_asked) == 1 and _asked[0][0] == "zzz"
                            and _asked[0][3] == "ASK_2AI")
                globals()["_record_issue"] = lambda *a: False    # 載せられない場合
                _record_question("zzz", "試験機", "天井はどれですか")
                _no_raise = True
            except Exception:                        # noqa: BLE001
                _ok_call, _no_raise = False, False
            finally:
                globals()["_record_issue"] = _keep_ledger_fn
            t("★★2AIで決まらなかった質問はその晩のログへ残す★★",
              _ok_call)
            t("★★ログへ残せなくても公開を止めない★★", _no_raise)
            # ★公開より先に載せる★（2026-08-12・依頼163の2）
            #   公開の途中で落ちると、質問がどこにも残らなくなる。
            _src = inspect.getsource(run_one)
            t("★★2AIへの質問は公開より先に台帳へ載せる★★",
              _src.index("_ledger_questions(out, name)")
              < _src.index("machine = _ba.build_machine("))
            t("　台帳に載せられなかったら問題として残す（黙って消さない）",
              "2AIへの質問を台帳に載せられません"
              in inspect.getsource(_ledger_questions))
            # ★★止まった機種でも台帳へ載せる★★（2026-09-10・CodexのP0）
            #   ★直す前は公開まで進んだ機種にしか効かなかった★＝
            #   読めなくて止まった機種ほど、翌朝のまとめに残らなかった。
            # ★数ではなく「止まる道に載っているか」で見る★（2026-09-15・台帳#669）
            #   ★直す前は呼び出しの個数を数えていた★ので、
            #   ★同じことをする道を1本に整理しただけで赤くなった★
            #   （＝守りは同じなのに、字面が減っただけで落ちる試験）。
            _stop_path = _src[_src.index(
                'if out["blocked"] or not usable_mat:'):]
            _stop_path = _stop_path[:_stop_path.index("return out")]
            t("★★止まった機種の問いも台帳へ載せる★★"
              "（★いちばん読めていない機種ほど届かなかった★）",
              "_ledger_questions(out, name)" in _stop_path)
            t("　質問は run_one が持ち回る（黙って捨てない）",
              'out["ask_2ai"] = _ba.checker_questions(mat)'
              in inspect.getsource(run_one))
            # ★同定の失敗は「文言」ではなく「印」で止める★（依頼166のP0）
            #   止める判定は決まった文言の一致で見ていたので、
            #   新しい同定（P-WORLD）の文言は一致せず、
            #   **同定が失敗しても公開が止まらなかった**（実際に確かめた）。
            _idf = [f"{IDENTITY_FAILED} メーカーが食い違います",
                    f"{IDENTITY_FAILED} 機種名が一致しません",
                    f"{IDENTITY_FAILED} パチスロのページではありません",
                    f"{IDENTITY_FAILED} 導入開始の日付が読めません",
                    f"{IDENTITY_FAILED} 機種ページを取得できません: timeout"]
            t("★★同定の失敗は必ず公開を止める★★（文言に頼らない）",
              all(_blocking([x]) for x in _idf))
            #   ★対照実験★＝印を外すと、どれも止まらない
            t("　（対照）印が無いと素通りする",
              not any(_blocking([x.replace(IDENTITY_FAILED, "").strip()])
                      for x in _idf))
            # ★メーカーが読めないページは同定成功にしない★（依頼167のP0）
            # ★下位が黙っていても、上位が止めることを見る★（依頼168のP2）
            #   偽の fetch に問題を持たせると、下位が止めた後の
            #   「印付け」しか見ないことになり、
            #   **上位自身の守りを壊しても試験が通って**しまう。
            import dmm_machine as _dm_mod
            _keep_fetch2 = _dm_mod.fetch
            _dm_mod.fetch = lambda mid, **k: {
                "id": str(mid), "url": "https://p-town.dmm.com/machines/5049",
                "heading": "スマスロ タコスロ （新台スマスロ）パチスロ｜天井",
                "model_code": "LB/タコスロBD", "has_model_code": True,
                "maker": "",                       # ★メーカーが読めなかった★
                "release_date": "2026-09-07", "release_precision": "day",
                "release_raw": "2026年09月07日（月）予定", "planned": True}
            try:
                _r = _verify_dmm(
                    "スマスロ タコスロ",
                    "https://p-town.dmm.com/machines/5049",
                    "universal", "2026-09")
            finally:
                _dm_mod.fetch = _keep_fetch2
            t("★★下位が黙っていても、上位がメーカー空を止める★★"
              "（公開まで止まる）",
              bool(_blocking(_r["problems"]))
              and any("メーカーを読めませんでした" in x for x in _r["problems"]))
            # ★★新台の範囲（導入月）を見るかは、呼ぶ側が決める★★
            #   （2026-10-01・更新タスクの自己修正）★直す前は常に見ていた★ので、
            #   公開済みの機種の本人性を確かめ直す育成レーンが、
            #   ★導入2か月目から毎朝「新台の範囲外」で止まっていた★
            #   （実例＝garei_zero_re 2026-08-17 / dmm_5089 2026-08-03）。
            #   ★新台を見つける経路（既定）は今までどおり止める★。
            _dm_mod.fetch = lambda mid, **k: {
                "id": str(mid), "url": "https://p-town.dmm.com/machines/5049",
                "heading": "スマスロ タコスロ （新台スマスロ）パチスロ｜天井",
                "model_code": "LB/タコスロBD", "has_model_code": True,
                "maker": "ユニバーサル",
                "release_date": "2025-01-06", "release_precision": "day",
                "release_raw": "2025年01月06日（月）", "planned": False}
            try:
                _old_def = _verify_dmm(
                    "スマスロ タコスロ",
                    "https://p-town.dmm.com/machines/5049",
                    "universal", "2025-01")
                _old_grow = _verify_dmm(
                    "スマスロ タコスロ",
                    "https://p-town.dmm.com/machines/5049",
                    "universal", "2025-01", require_recent=False)
                _old_top = verify_official(
                    "スマスロ タコスロ",
                    "https://p-town.dmm.com/machines/5049",
                    "universal", "2025-01", require_recent=False)
            finally:
                _dm_mod.fetch = _keep_fetch2
            t("　新台を見つける経路（既定）は、古い機種を「新台の範囲外」で止める",
              any("新台の範囲外" in x for x in _old_def["problems"]))
            t("★★育成（require_recent=False）は、導入から時間がたった"
              "公開済みの機種を「新台の範囲外」で止めない★★",
              not _old_grow["problems"] and _old_grow["release"] == "2025-01-06")
            t("　入口（verify_official）も引数をDMMの確認まで渡す",
              not _old_top["problems"])
            # ★名前の読み直しはDMMの読み方で★（2026-08-16・台帳#376）
            #   DMMの見出しはSEOの飾りつきなので、**見出しから機種名を作らない**。
            #   ここは「待ち行列が覚えている名前が、まだそのページの機種を
            #   指しているか」だけを見る（指していなければ使い回しの疑い）。
            _dmf = os.path.join(BASE, "tests", "fixtures",
                                "dmm_machine_5049.html")
            if os.path.isfile(_dmf):
                import dmm_machine as _dmm
                _dhtml = io.open(_dmf, encoding="utf-8").read()
                _keep_fetch = _dmm.fetch
                _dmm.fetch = lambda mid, **k: _dmm.parse(_dhtml, str(mid))
                try:
                    _w = fill_missing({
                        "name": "スマスロ タコスロ",
                        "identity_url": "https://p-town.dmm.com/machines/5049",
                        "maker": "universal", "release": "2026-08"})
                    _w2 = fill_missing({
                        "name": "スマスロ北斗の拳",
                        "identity_url": "https://p-town.dmm.com/machines/5049",
                        "maker": "universal", "release": "2026-08"})
                finally:
                    _dmm.fetch = _keep_fetch
                t("★★DMMの見出しから機種名を作らない★★"
                  "（飾りつきの見出しを名前にすると全件が使い回し扱いになる）",
                  _w["name"] == "スマスロ タコスロ"
                  and not _w.get("_name_conflict"))
                t("★★それでも使い回しの疑いは止める★★（別機種の名前なら印を付ける）",
                  bool(_w2.get("_name_conflict")))
                t("　導入年月も機種ページから直す", _w["release"] == "2026-09")
            else:
                t("★試験用の保存ページがありません（tests/fixtures）★", False)
            # ★手で渡すときの入口を、実際に main() で確かめる★
            #   （2026-08-13・依頼171のP3）引数の判定や受け渡しが将来外れても
            #   気づけるように、通し（main）で見る。
            def _main_rc(argv):
                _keep_argv, _keep_run = sys.argv, globals()["run_one"]
                _called = {}
                globals()["run_one"] = lambda *a, **k: (
                    _called.update(k), {"wrote": [], "problems": [],
                                        "blocked": [], "slug": None})[1]
                sys.argv = ["add_machine_run.py"] + argv
                try:
                    return main(), _called
                except SystemExit as e:          # noqa: PERF203
                    return (e.code or 0), _called
                finally:
                    sys.argv, globals()["run_one"] = _keep_argv, _keep_run

            _pwu = "https://www.p-world.co.jp/machine/database/10513"
            _rc1, _c1 = _main_rc(["--name", "試験機", "--official-url", _pwu,
                                  "--maker", "kitadenshi", "--release", "2026-10"])
            t("★★P-WORLDのURLを手で渡すとき、名乗りが無ければ止まる★★",
              _rc1 == 1 and not _c1)
            _rc2, _c2 = _main_rc(["--name", "試験機", "--official-url",
                                  _pwu + "?utm=1", "--maker", "kitadenshi",
                                  "--release", "2026-10", "--expect-maker", "北電子"])
            t("★★URLの形が違えば、直し方を示して止まる★★",
              _rc2 == 1 and not _c2)
            t("　一覧カードの証跡は今までどおり",
              "#card2" in _evidence_ref({"identity_evidence": {
                  "list_html_sha256": "abc", "card_index": 2}}))

            t("★★天井・AT・CZ・リセットだけ採れた機種も「材料あり」と数える★★"
              "（基本スペック直下しか見ず記事を永久に作れなかった・Codex57回目"
              "／リセットは依頼160のP1-6）",
              not usable_material(_only_model)
              and all(len(v) == 1 for v in _mods.values())
              and set(_mods["resets"]) == {"resets#0"})
            # ★★読者に届く事実がゼロのページを作らない★★
            #   （2026-08-29・台帳#497／自分で再現した）
            #   ★型（machine_profile）は読者に出ない★＝ページの品質ラインを
            #   選ぶだけの裏方。それだけで「材料あり」と数えていたので、
            #   機種名と登場時期だけ・7つの箱すべて「未確認です」という
            #   ページが黙って公開される入口になっていた。
            def _only(**kw):
                return {"adopted": dict(kw), "ceilings": {"adopted": []},
                        "at_specs": {"adopted": []}, "czs": {"adopted": []},
                        "resets": {"adopted": []}, "gameplays": {"adopted": []}}

            _prof = {"value": {"profile": "AT_CZ"}, "sources": ["a"]}
            t("★★型だけでは「材料あり」と数えない★★"
              "／★読者に出ない項目なので、中身ゼロのページが公開されていた★",
              not usable_material(_only(machine_profile=_prof)))
            t("　型式名と型だけでも数えない",
              not usable_material(_only(model_code={"value": "L/1"},
                                        machine_profile=_prof)))
            t("★★『天井はありません』は読者に出る事実なので数える★★"
              "／★裏方をまとめて外すと、天井なし機種が永久に作れなくなる★",
              bool(usable_material(_only(
                  ceiling_state={"value": {"state": "NONE"},
                                 "sources": ["a", "b"]}))))
            t("　読者に出る値（コイン持ち）は今までどおり数える",
              bool(usable_material(_only(
                  games_per_50={"value": {"games": 31.0},
                                "sources": ["a", "b"]}))))

            t("★★機種名の芯が変わったURLは公開へ進めない★★"
              "（使い回し検知が公開を止めていなかった・Codex41回目）",
              "_name_conflict" in inspect.getsource(fill_missing)
              and "_name_conflict" in inspect.getsource(main))
            # ★かぎ括弧の実在題（山佐・大都）を公開前照合が通す★（Codex42回目）
            _nw._get = lambda u, timeout=20: (
                "<title>「スマスロパリピ孔明」公式サイト</title>"
                "<body>パチスロ 2026年8月導入</body>")
            v6 = verify_official("スマスロパリピ孔明",
                                 "https://m.example/products/slot/prskkm/", "m")
            _nw._get = lambda u, timeout=20: (
                "<title>大都技研「スロット ワールドダイスター」製品サイトはこちら!"
                "</title><body>スロット 2026年8月導入</body>")
            # ★社名入りの題は「その社の照合」で通す★（2026-08-02・Codex53回目
            #   で他社名の題を拒むようにしたため、期待メーカーを大都に合わせる。
            #   本番でもこの題は大都の機種の照合でしか現れない）
            v7 = verify_official("スロット ワールドダイスター",
                                 "https://d.example/slot/wds/", "daito_test")
            t("★★かぎ括弧の実在題（山佐・大都）を公開前照合が通す★★"
              "（大都の8月導入機を出せない経路だった・Codex42回目）",
              not any("一致しません" in x for x in v6["problems"])
              and not any("一致しません" in x for x in v7["problems"]))
            t("★★他社名入りの題は、別メーカーの照合では通さない★★（Codex53回目）",
              any("一致しません" in x for x in verify_official(
                  "スロット ワールドダイスター",
                  "https://m.example/products/slot/wds/", "m")["problems"]))
            _nw._get = lambda u, timeout=20: (
                "<title>「スマスロパリピ孔明SP」公式サイト</title>"
                "<body>パチスロ 2026年8月導入</body>")
            v8 = verify_official("スマスロパリピ孔明",
                                 "https://m.example/products/slot/prskkm/", "m")
            t("　かぎ括弧でも派生機（…SP）は通さない",
              any("一致しません" in x for x in v8["problems"]))
            t("★★L/Sが入れ替わる使い回しに追随しない★★（芯はL/Sを落とす・Codex42回目）",
              "規格の印が変わっています" in inspect.getsource(fill_missing))
            t("★★公式名にL/Sが無くても、型式名の印があれば通す★★"
              "（北電子マイジャグラーVIを一律人送りにしていた・Codex43回目）",
              "型式名の印" in inspect.getsource(gather)
              and "からも読めません" in inspect.getsource(gather))
            # ★メンテ画面のまま公開へ進めない通し試験★（Codex45回目）
            _nw._get = lambda u, timeout=20: (
                "<title>Access Denied</title><p>ただいまメンテナンス中です</p>")
            r45 = run_one("L試験機", "https://m.example/products/slot/zzz/",
                          "m", "2026-09")
            t("★★公式がメンテ画面なら、材料がそろっても書かない★★"
              "（RETRYABLEに足した時BLOCKINGへ入れ忘れた・Codex45回目）",
              "preview" not in r45
              and any("読める状態ではありません" in x for x in r45["blocked"]))
            # ★かぎ括弧の外の派生印★（Codex46回目）
            _nw._get = lambda u, timeout=20: (
                "<title>「スマスロ試験機」SP公式サイト</title>"
                "<h1>スマスロ試験機 SP</h1><body>パチスロ 2026年9月導入</body>")
            v9 = verify_official("スマスロ試験機",
                                 "https://m.example/products/slot/shiken/", "m")
            t("★★かぎ括弧の外の派生印（SP）を通さない★★（Codex46回目）",
              any("一致しません" in x for x in v9["problems"]))
            _nw._get = lambda u, timeout=20: (
                "<title>大都技研「スロット ワールドダイスター」製品サイトはこちら!"
                "</title><body>スロット 2026年8月導入</body>")
            v10 = verify_official("スロット ワールドダイスター",
                                  "https://d.example/slot/wds/", "daito_test")
            t("　実在形（社名＋定型句）は引き続き通る",
              not any("一致しません" in x for x in v10["problems"]))
            t("★★人間確認済みの控え（release_overrides）だけ最後に使う★★"
              "（山佐は導入年月が画像のみ・Codex46回目）",
              "_release_override" in inspect.getsource(verify_official)
              and "read_json(RELEASE_OVERRIDES" in inspect.getsource(_release_override))
            t("★★名鑑2票一致の月は「公式が無言の時だけ」使う★★（Codex47回目）",
              "directory_release" in inspect.getsource(gather)
              and "名鑑2票一致の月を使用" in inspect.getsource(run_one)
              and "not release" in inspect.getsource(run_one))
            # ★定型句を種目の証拠にしない★（Codex50回目）
            _nw._get = lambda u, timeout=20: (
                "<title>北斗の拳|パチンコ・パチスロメーカー</title>"
                "<h1>ぱちんこ 北斗の拳</h1><body>2026年9月導入</body>")
            v11 = verify_official("北斗の拳",
                                  "https://m.example/products/slot/hokuto/", "m")
            t("★★企業定型句の「パチスロ」でぱちんこページを通さない★★（Codex50回目）",
              any("パチスロのページに見えません" in x for x in v11["problems"]))
            # ★隠しh1と共存語で種目を偽装できない★（Codex55回目）
            _nw._get = lambda u, timeout=20: (
                "<title>L対象機</title><h1>パチンコ L対象機</h1>"
                "<h1 hidden>パチスロ</h1><body>2026年9月導入</body>")
            v12 = verify_official("L対象機",
                                  "https://m.example/products/slot/tgt/", "m")
            t("★★隠しh1の「パチスロ」でパチンコページを通さない★★"
              "（可視h1限定＋パチンコ語は共存でも打ち消さない・Codex55回目）",
              any("パチスロのページに見えません" in x for x in v12["problems"]))
            _nw._get = lambda u, timeout=20: "<title>Lすーぱぁびん娘|EXAMPLE</title>"
            t("★★既に登録されている機種は作らない★★（実際に二重登録できた・2026-07-31）",
              _blocking(["既に登録されている疑い: slug=super_binmusume"]))
            # ★★「名鑑が足りない」は公開を止める理由にしない★★
            #   （2026-09-15・運営者の指示）
            #   ＞ 機械的なところで止まっているものは止まらずに2AIに回すように。
            #   ★直す前★＝この文が止める理由に数えられていたので、
            #     2AIが値を確定させても、その機種は永久に記事にならなかった。
            #   ★独立2出典の決まりは票の数え方が守っている★（ここではない）。
            t("★★名鑑が2件そろわないことは、公開を止める理由にしない★★"
              "（★止めると、2AIが確定させても記事にならない★）",
              not _blocking([
                  "名鑑の個別ページが 1 件しか見つかりません（2件以上が要る）",
                  "名鑑の個別ページが 0 件しか残りません"
                  "（取れない・転送されるページを除いた結果）"]))
            # ★★2026-09-18：名前の一致・転載の疑いも2AIへ回した★★
            #   ★対照は「読者に別の機種が出るもの」に置き換える★＝
            #   パチンコ機／別機種の資料が混ざる、はいまも止める。
            t("　（対照）読者に別の機種が出るものは、いまも止める",
              _blocking(["パチスロのページに見えません（題・見出しに…）"])
              and _blocking(["名鑑ごとに型式名が食い違っています: a と b"])
              and not _blocking(["公式ページと名前が一致しません"])
              and not _blocking(["転載の疑い: a と b の本文が 99% 一致"]))
            # ★★転載の疑いは「止める」代わりに「1票にまとめる」★★
            #   （2026-09-18・Codexの指摘＝名簿から外した瞬間、同じ誤りを
            #     写した2ページが独立2出典として通る状態になっていた）
            _sus = [{"a": "b.example", "b": "a.example", "ratio": 0.99}]
            _u = ["https://a.example/x", "https://www.b.example/y",
                  "https://c.example/z"]
            _lk = [{"url": u} for u in _u]
            _mg = merge_transcription(_sus, _u, _lk, "zzz")
            t("★★転載の疑いは、片方を票と材料から外す★★"
              "（★止めない＝機種まるごとは進む★）",
              _mg["urls"] == ["https://a.example/x", "https://c.example/z"]
              and _mg["dropped"] == ["https://www.b.example/y"])
            t("　外れるのは名前の大きいほう（決め打ち＝意味の判断をしない）",
              [r["url"] for r in _mg["looks"]]
              == ["https://a.example/x", "https://c.example/z"])
            t("　2AIには必ず聞く（本当に写しか・登録簿に書くべきか）",
              len(_mg["questions"]) == 1
              and "同じ出どころ" in _mg["questions"][0]["text"]
              and _mg["questions"][0]["key"].startswith("lineage:zzz:"))
            t("　疑いが無ければ1つも外さない",
              merge_transcription([], _u, _lk, "zzz")["urls"] == _u
              and not merge_transcription([], _u, _lk, "zzz")["dropped"])
            t("　元の一覧は書き換えない（写しの上で作る）",
              _u == ["https://a.example/x", "https://www.b.example/y",
                     "https://c.example/z"])
            t("★★止める理由には戻さない★★"
              "（★機種まるごと止めるのが2か月止めた形★）",
              not _blocking(["転載の疑い: a と b の本文が 99% 一致"]))
            t("★材料集めの本体が、実際に1票へまとめている★（配線・罠③）",
              not transcription_wiring_problems())
            t("★「確かめられなかった相手」を材料を読む直前に数え直している★"
              "（配線・罠③。判定そのものは adoption_basis の試験が見る）",
              not solo_ctx_wiring_problems())
            # ★★台帳の本文が、質問文と同じ場所へ案内しているか★★
            #   （2026-09-18・Codexの指摘＝相乗りさせたせいで、
            #     「登録簿に書いて」と聞きながら本文は
            #     「maker_identity_cache へ控えて」と案内していた）
            _b_lin = question_record_body("問い", "ASK_2AI_LINEAGE")
            _b_mak = question_record_body("問い", "ASK_2AI_MAKER")
            _b_def = question_record_body("問い")
            t("★★同じ出どころかの問いは、登録簿へ案内する★★",
              "source-registry.json" in _b_lin
              and "maker_identity_cache" not in _b_lin
              and "confirmed_values" not in _b_lin)
            # ★★合成した姿で見る★★（2026-09-18・Codexの3回目の指摘）
            #   ★直す前は案内文だけを見ていた★ので、
            #   質問文が「独立なら手がかりを挙げて」と言い、案内文が
            #   「その答えは採りません」と言う**正反対の指示**に気づけなかった。
            _whole = question_record_body(_mg["questions"][0]["text"],
                                     "ASK_2AI_LINEAGE")
            t("★★問いと案内文を合わせても、言っていることが1つ★★"
              "（★独立なら手がかりを、と聞きながら『採りません』とは書かない★）",
              "採りません" in _whole
              and "手がかりを逐語で挙げて" not in _whole)
            t("　メーカー表記の問いは、いままでどおり控えへ案内する",
              "maker_identity_cache" in _b_mak
              and "source-registry.json" not in _b_mak)
            t("　ほかの問いは、いままでどおり確定値へ案内する",
              "confirmed_values" in _b_def
              and "maker_identity_cache" not in _b_def)
            t("　実データでも既存機種を見つけられる",
              _cd.find_duplicates("Lすーぱぁびん娘"))
            # ★名前が違っても、公式URL・型式名で捕まえる★（Codex指摘・2026-07-31）
            import json as _json
            import tempfile as _tmp
            _real_m = _cd.MACHINES
            _dir = _tmp.mkdtemp(prefix="uchi_dup_")
            try:
                _f = os.path.join(_dir, "machines.json")
                with open(_f, "w", encoding="utf-8") as _fh:
                    _json.dump([{"slug": "aaa", "name": "ぜんぜん違う名前",
                                 "identity": {
                                     "official_product_url":
                                         "https://www.example.jp/products/slot/x/",
                                     "regulatory_model_code": "Lびん娘NY1"}}],
                               _fh, ensure_ascii=False)
                _cd.MACHINES = __import__("pathlib").Path(_f)
                t("★★名前が違っても公式URLが同じなら疑う★★"
                  "（追跡パラメータ・wwwの有無は無視する）",
                  _cd.find_duplicates("新しい名前", official_urls=[
                      "https://example.jp/products/slot/x?utm_source=z"]))
                t("★名前が違っても型式名が同じなら疑う★",
                  _cd.find_duplicates("新しい名前", model_codes=["Ｌびん娘 NY1"]))
                t("　手がかりが無ければ疑わない（型式が無いこと自体は警告にしない）",
                  not _cd.find_duplicates("新しい名前"))
            finally:
                _cd.MACHINES = _real_m
                __import__("shutil").rmtree(_dir, ignore_errors=True)
            t("　実在しない名前なら重複としない",
              not _cd.find_duplicates("そんな機種はありませんXYZ"))
            t("★★公式ページを開けないときは記事を作らない★★（機種を確かめられていない）",
              _blocking(["公式ページを取得できません: 取得できません（URLError）"]))
            _nw._get = lambda u, timeout=20: (
                _ for _ in ()).throw(RuntimeError("開けない"))
            r5 = run_one("L試験機", "https://m.example/products/slot/zzz/", "m", "2026-09")
            t("★★試したときの架空機種は待ち行列に入れない★★（実際に混入した）",
              _remember("通し確認機ZZZ",
                        "https://m.example/products/slot/zzz_x/", "m",
                        "2026-09", ["名鑑の個別ページが 1 件"]) is None)
            t("★★詰まっている機種が後ろを塞がない★★"
              "（最古の1件しか見ず、最大60日待たされていた・Codex18回目）",
              len(pick_work({"items": {
                  f"q_{i}": {
                      "queue_id": f"q_{i}", "state": "READY",
                      "name": f"n{i}", "identity_url": f"https://x/{i}",
                      "maker": "m", "release": "2026-09",
                      "first_seen": f"2026-07-0{i+1}",
                      "last_try": "", "tries": 1} for i in range(3)}})) == 3)
            t("★★一晩に見る件数に上限を置かない★★（2026-08-07・運営者決定）",
              len(pick_work({"items": {
                  f"q_{i}": {
                      "queue_id": f"q_{i}", "state": "READY",
                      "name": f"n{i}", "identity_url": f"https://x/{i}",
                      "maker": "m", "release": "2026-09",
                      "first_seen": "2026-07-01",
                      "last_try": "", "tries": 1} for i in range(30)}})) == 30)
            t("★★DMMに載るのを待っている控えは記事づくりの列に入れない★★"
              "（入れると毎晩『試した』ことになり、待っているだけで打ち切られる）",
              pick_work({"items": {"q_1": {"queue_id": "q_1",
                  "state": "AWAITING_DMM_ID", "name": "待ち",
                  "identity_url": "", "maker": "", "release": "2026-11",
                  "first_seen": "2026-07-01", "last_try": "",
                  "tries": 1}}}) == [])
            _dtm = __import__("datetime").datetime

            def _late(h, m, sch=True):
                return past_deadline(_dtm(2026, 8, 8, h, m), scheduled=sch)
            t("　代わりに時刻で区切る（更新タスクとぶつからないため）",
              _late(5, 30) and not _late(2, 0) and not _late(23, 45))
            t("★★遅れて起動した無人実行も止める★★（2026-08-11・台帳#293）"
              "＝以前は08:00より後だと締切が効かず、件数無制限で走れた",
              _late(8, 30) and _late(14, 0) and _late(22, 59))
            t("　手で流すときは締切を効かせない（人が見ている）",
              not _late(14, 0, sch=False) and not _late(5, 30, sch=False))
            # ★★ロックを失ったら、出す手前で全部止まる★★（依頼154の②）
            #   ここが無いと、30分以上止まってロックが別の実行へ移ったあと
            #   復帰した旧い実行が、そのままコミット・pushできてしまう。
            #   ★再開経路（retry_push_first）も push_after_publish を通る★
            _keep_lost = list(_LOCK_LOST)
            _keep_ctx = os.environ.get("UCHIDOKORO_LOCK_CTX")
            try:
                _LOCK_LOST.clear()
                os.environ.pop("UCHIDOKORO_LOCK_CTX", None)
                t("　ロックを持っていれば関所は通る（手動＝CTX無し）",
                  lock_still_mine("試験") == [])
                _LOCK_LOST.append("生存信号を打てません")
                t("★★生存信号を失ったら出さない★★",
                  bool(lock_still_mine("試験")))
                _LOCK_LOST.clear()
                os.environ["UCHIDOKORO_LOCK_CTX"] = os.path.join(
                    _tmpdir, "no_such_ctx.json")
                t("★★CTXはあるが今は持っていない場合も出さない★★",
                  bool(lock_still_mine("試験")))
                _LOCK_LOST.append("失った")
                t("★★失った状態では push_after_publish が入口で止まる★★"
                  "（未完了公開の再開経路もここを通る）",
                  bool(push_after_publish("dummy_slug")))

                # ★★3か所の配置を、順序つきで固定する★★（依頼155の②）
                #   入口だけを見ていると、commit直前・push直前の検査が
                #   消えても気づけない。「何回目の確認で落とすか」を変えて、
                #   git が呼ばれないことまで確かめる。
                _keep_lsm = globals()["lock_still_mine"]
                _keep_run = globals()["subprocess"].run
                try:
                    # (何回目の確認で落とすか, 名前, 呼ばれてはいけない, 呼ばれるべき)
                    for stop_at, jp, ban, must in (
                            (2, "コミットの直前", ("commit", "push"), ()),
                            (3, "pushの直前", ("push",), ("commit",))):
                        seen, gits = [0], []

                        def _lsm(where, _n=stop_at, _s=seen):
                            _s[0] += 1
                            return [] if _s[0] < _n else [f"{where}: 止めます"]

                        def _run(cmd, *a, **k):
                            if cmd and cmd[0] == "git":
                                gits.append(cmd[1] if len(cmd) > 1 else "")
                            class R:
                                returncode, stdout, stderr = 0, "", ""
                            return R()
                        globals()["lock_still_mine"] = _lsm
                        globals()["subprocess"].run = _run
                        out = push_after_publish("dummy_slug")
                        t(f"★★{jp}で失ったら、そこから先へ進まない★★",
                          bool(out) and not any(g in gits for g in ban)
                          and all(g in gits for g in must))
                finally:
                    globals()["lock_still_mine"] = _keep_lsm
                    globals()["subprocess"].run = _keep_run

                # ★再開経路の3分岐とも、出す経路を必ず通る★（依頼156のP2）
                #   以前は「何か返ってくれば合格」だったので、
                #   push_after_publish を呼ばずに別の理由で失敗しても通った。
                _keep_pap = globals()["push_after_publish"]
                try:
                    # ★3分岐とも、呼ばれ方（slugと already_committed）まで見る★
                    #   （依頼157のP2）以前は slug しか見ておらず、
                    #   誤った already_committed で呼んでも通った。
                    #   ★COMMITTED は実データと同じく sha を持つ★（依頼158のP2）
                    #     再開側は sha と現在のHEADの一致を見てから進むので、
                    #     空のままだとその判定を素通りしていた。
                    for stage, committed, on_top, sha in (
                            ("WRITTEN", False, False, ""),
                            ("WRITTEN", True, True, ""),
                            ("COMMITTED", True, False, "headcommit"),
                            # ★記録したコミットが先端でない＝人が確かめる★
                            #   （出さずに止まるので called は空のまま）
                            ("COMMITTED", None, False, "furuisha")):
                        called = []
                        globals()["push_after_publish"] = (
                            lambda slug, already_committed=False, _c=called:
                            _c.append((slug, already_committed))
                            or ["入口で止めました"])
                        io.open(PUSH_PENDING, "w", encoding="utf-8").write(
                            json.dumps({"slug": "t_resume", "sha": sha,
                                        "stage": stage,
                                        "parent": "oyacommit" if on_top else "",
                                        "at": "2026/08/11 00:00:00"}))
                        _keep_top = globals()["_committed_on_top"]
                        _keep_head = globals()["_head"]
                        try:
                            globals()["_committed_on_top"] = (
                                lambda parent, slug, _v=on_top: _v)
                            globals()["_head"] = (lambda _v=sha: "headcommit" if _v != "furuisha" else "atarasii")
                            out = retry_push_first()
                        finally:
                            globals()["_committed_on_top"] = _keep_top
                            globals()["_head"] = _keep_head
                        if committed is None:
                            t("★★記録したコミットが先端でなければ、出さずに止まる★★"
                              "（あとから別のコミットが乗っている＝人が確かめる）",
                              bool(out) and called == []
                              and any("別のコミット" in x for x in out))
                        else:
                            t(f"　未完了公開（{stage}/コミット済み={committed}）の再開も、"
                              "出す経路を必ず通る",
                              bool(out) and called == [("t_resume", committed)])
                    # ★★もう出してあるなら、人を待たずに先へ進む★★
                    #   （2026-08-29・台帳#495）
                    #   ★直す前はここで必ず人待ちになり、
                    #     夜の公開が丸ごと止まっていた★
                    _keep_lost2 = list(_LOCK_LOST)
                    _keep_ctx2 = os.environ.pop("UCHIDOKORO_LOCK_CTX", None)
                    _LOCK_LOST.clear()          # ★手前の試験の後片づけ★
                    for pub_ok in (True, False):
                        called = []
                        globals()["push_after_publish"] = (
                            lambda slug, already_committed=False, _c=called:
                            _c.append((slug, already_committed))
                            or ["入口で止めました"])
                        io.open(PUSH_PENDING, "w", encoding="utf-8").write(
                            json.dumps({"slug": "t_resume", "sha": "furuisha",
                                        "stage": "COMMITTED", "parent": "",
                                        "at": "2026/08/29 00:00:00"}))
                        _keep_head = globals()["_head"]
                        _keep_pub = globals()["_already_published"]
                        try:
                            globals()["_head"] = lambda: "atarasii"
                            globals()["_already_published"] = (
                                lambda sha, _v=pub_ok:
                                (_v, "" if _v else "ためしの理由"))
                            out = retry_push_first()
                        finally:
                            globals()["_head"] = _keep_head
                            globals()["_already_published"] = _keep_pub
                        gone = not os.path.isfile(PUSH_PENDING)
                        if pub_ok:
                            t("★★もう出してあると確かめられたら、"
                              "目印を消して先へ進む★★"
                              "（直す前はここで毎晩止まり、公開0件が続いた）",
                              out == [] and gone and called == [])
                        else:
                            t("　対照実験：出してあると確かめられなければ、"
                              "いままでどおり止まる",
                              bool(out) and not gone and called == []
                              and any("別のコミット" in x for x in out))
                        try:
                            os.remove(PUSH_PENDING)
                        except OSError:
                            pass

                    # ★★ロックを失っていたら、出してあっても消さない★★
                    #   （Codexのレビュー15・重大②）
                    #   ★ロックは貸出★なので、止まっている間に別の実行へ移り、
                    #   その実行が新しい目印を書いていることがある。
                    _LOCK_LOST.append("ためしに失った")
                    try:
                        io.open(PUSH_PENDING, "w", encoding="utf-8").write(
                            json.dumps({"slug": "t_resume", "sha": "furuisha",
                                        "stage": "COMMITTED", "parent": "",
                                        "at": "2026/08/29 00:00:00"}))
                        _keep_head4 = globals()["_head"]
                        _keep_pub4 = globals()["_already_published"]
                        try:
                            globals()["_head"] = lambda: "atarasii"
                            globals()["_already_published"] = (
                                lambda sha: (True, ""))
                            out = retry_push_first()
                        finally:
                            globals()["_head"] = _keep_head4
                            globals()["_already_published"] = _keep_pub4
                        t("★★ロックを失っていたら、出してあっても"
                          "目印を消さない★★"
                          "（別の実行が書いた目印を消してしまう）",
                          bool(out) and os.path.isfile(PUSH_PENDING))
                    finally:
                        _LOCK_LOST.clear()
                        try:
                            os.remove(PUSH_PENDING)
                        except OSError:
                            pass

                    # ★★「もう出してある」の条件を1つずつ試す★★
                    #   ★先端の求め方そのものは prepush_gate の試験★
                    #   （2026-08-29・Codexのレビュー17で、同じ規則を
                    #     2か所に書かない形へ移した）。
                    #   ここで見るのは、この関数が足している2つだけ。
                    _FK = {"tip": ("aaa", ""), "head": "aaa", "anc_rc": 0}

                    def _fake_anc(args, **kw):
                        class R:
                            returncode = _FK["anc_rc"]
                            stdout = ""
                            stderr = ""
                        return R()

                    _keep_run = globals()["_run_capped"]
                    _keep_head2 = globals()["_head"]
                    _keep_tip = _pg.remote_main_tip
                    try:
                        globals()["_run_capped"] = _fake_anc
                        globals()["_head"] = lambda: _FK["head"]
                        _pg.remote_main_tip = (
                            lambda timeout=0: _FK["tip"])
                        t("　★全部そろったら「出してある」★",
                          _already_published("furuisha") == (True, ""))
                        _FK["tip"] = ("", "公開先が main ではありません")
                        t("★★公開先の先端が分からなければ"
                          "「出してある」と言わない★★"
                          "（手元にある何かを公開先と取り違えない）",
                          _already_published("furuisha")[0] is False)
                        _FK["tip"] = ("aaa", "")
                        _FK["head"] = "furui"
                        t("★★手元の先端が公開先の先端と違えば"
                          "言わない★★"
                          "（古いところから次の新台を作らせない）",
                          _already_published("furuisha")[0] is False)
                        _FK["head"] = "aaa"
                        _FK["anc_rc"] = 1
                        t("　★記録した sha が先端の祖先でなければ"
                          "言わない★",
                          _already_published("furuisha")[0] is False)
                        _FK["anc_rc"] = 128
                        t("　★祖先を確かめられない異常を"
                          "「まだ出ていません」と断定しない★",
                          "確かめられません"
                          in _already_published("furuisha")[1])
                        _FK["anc_rc"] = 0

                        def _boom_head():
                            raise OSError("ためしの時間切れ")
                        globals()["_head"] = _boom_head
                        t("★★手元の先端を調べられなくても、例外にせず"
                          "理由を返す★★"
                          "（ここで落ちると、その晩の公開が0件になる）",
                          _already_published("furuisha")[0] is False)
                    finally:
                        globals()["_run_capped"] = _keep_run
                        globals()["_head"] = _keep_head2
                        _pg.remote_main_tip = _keep_tip

                    # ★★重大②：消す直前に、目印が書き換わっていないか★★
                    #   ★ロックは貸出なので、止まっている間に別の実行へ移り、
                    #     その実行が新しい目印を書いていることがある★
                    #   確かめずに消すと、別の実行が出す予定のものを消す。
                    _keep_head3 = globals()["_head"]
                    _keep_pub3 = globals()["_already_published"]
                    try:
                        globals()["_head"] = lambda: "atarasii"

                        #   ★1項目ずつ変える★（Codexのレビュー16・軽微③）
                        #   ★まとめて変えると、実装が slug しか見ていなくても
                        #     試験が緑のまま★（罠④）
                        for _key, _val, _jp in (
                                ("slug", "betsu_kishu", "機種"),
                                ("sha", "atarasiisha", "コミット"),
                                ("stage", "WRITTEN", "段階")):
                            def _swap(sha, _k=_key, _v=_val):
                                # ★戻る直前に、別の実行が新しい目印を書く★
                                _d = {"slug": "t_resume", "sha": "furuisha",
                                      "stage": "COMMITTED", "parent": "",
                                      "at": "2026/08/29 01:00:00"}
                                _d[_k] = _v
                                io.open(PUSH_PENDING, "w",
                                        encoding="utf-8").write(
                                            json.dumps(_d))
                                return True, ""
                            globals()["_already_published"] = _swap
                            io.open(PUSH_PENDING, "w",
                                    encoding="utf-8").write(json.dumps(
                                        {"slug": "t_resume",
                                         "sha": "furuisha",
                                         "stage": "COMMITTED", "parent": "",
                                         "at": "2026/08/29 00:00:00"}))
                            out = retry_push_first()
                            nokotta = os.path.isfile(PUSH_PENDING)
                            t(f"★★確かめている間に目印の{_jp}が"
                              "書き換わったら消さない★★"
                              "（別の実行が出す予定のものを消してしまう）",
                              bool(out) and nokotta
                              and any("書き換わりました" in x for x in out))
                            try:
                                os.remove(PUSH_PENDING)
                            except OSError:
                                pass
                    finally:
                        globals()["_head"] = _keep_head3
                        globals()["_already_published"] = _keep_pub3
                    _LOCK_LOST.clear()          # ★手前の試験の状態へ戻す★
                    _LOCK_LOST.extend(_keep_lost2)
                    if _keep_ctx2 is not None:
                        os.environ["UCHIDOKORO_LOCK_CTX"] = _keep_ctx2
                finally:
                    globals()["push_after_publish"] = _keep_pap
                    try:
                        os.remove(PUSH_PENDING)
                    except OSError:
                        pass
            finally:
                _LOCK_LOST.clear()
                _LOCK_LOST.extend(_keep_lost)
                if _keep_ctx is None:
                    os.environ.pop("UCHIDOKORO_LOCK_CTX", None)
                else:
                    os.environ["UCHIDOKORO_LOCK_CTX"] = _keep_ctx
            # ★試験が本番のどこにも書かないことを、まとめて確かめる★
            #   （2026-08-11・実際に2つ汚した＝台帳と未pushの目印）
            t("★★試験が本番の未pushの目印を触らない★★"
              "（dummy_slug が残り、次の実行が未完了公開として処理しかけた）",
              PUSH_PENDING.startswith(_tmpdir))
            t("★★試験が本番の待ち行列を触らない★★（架空機種が入り込んだ）",
              _pend.STORE.startswith(_tmpdir))
            t("　実際に開けない公式URLでは組み立てまで進まない",
              "preview" not in r5
              and any("公式ページを取得できません" in x for x in r5["blocked"]))
            # ★登場年月は今日の年月から作る★（2026-11-02・決め打ちの「2026年9月」が
            #   新台の範囲から外れた日から、中身と関係なくこの試験が落ちた＝罠⑳-b）
            #   ★今月ではなく前月にする★（Codex：今月だと「公式の値ではなく常に今月を返す」
            #   誤りをこの2件が見逃す。新台の範囲は前月を含む）
            import datetime as _dtm
            _today_ym = _dtm.date.today().replace(day=1) - _dtm.timedelta(days=1)
            _recent_txt = f"{_today_ym.year}年{_today_ym.month}月"
            _recent_iso = f"{_today_ym.year:04d}-{_today_ym.month:02d}"
            _nw._get = lambda u, timeout=20: (
                "<title>Lすーぱぁびん娘|EXAMPLE</title><body>パチスロ "
                + _recent_txt + " 登場</body>")
            t("　同じ機種なら通る",
              verify_official("Lすーぱぁびん娘", "https://m.example/products/slot/lbinko/",
                              "m")["problems"] == [])
            t("★★登場年月を渡さなくても、公式から必ず取って確かめる★★"
              "（空で渡せば検査ごと飛ばせた・Codex17回目）",
              verify_official("Lすーぱぁびん娘",
                              "https://m.example/products/slot/lbinko/",
                              "m")["release"] == _recent_iso)
            _nw._get = lambda u, timeout=20: (
                "<title>Lすーぱぁびん娘|EXAMPLE</title><body>パチスロ 2019年4月 登場</body>")
            t("★★古い機種を新台として出せない★★"
              "（--name の経路は新台の範囲を見ていなかった・Codex17回目）",
              any("範囲外" in x for x in verify_official(
                  "Lすーぱぁびん娘", "https://m.example/products/slot/lbinko/",
                  "m")["problems"]))
            # ---- 一覧カードでの同定（2026-08-04・Codex93回目の直し）
            import io as _io
            import ssl as _ssl
            import urllib.error as _ue
            real_cats = _nw.CATALOGS
            _cat = os.path.join(_tmpdir, "cat.json")
            _cardspec = {"card_tag": "li", "card_class": "slotItem",
                         "name_class": "name", "type_class": "category",
                         "year_class": "__year"}
            _nw.CATALOGS = _cat



            # ★★同定に使えるのはDMMの機種ページだけ★★（依頼217の指摘2）
            #   規約の関所は「通信してよいか」を決める。ちょんぼりすた・
            #   なな徹は材料として通信を許しているので、そのURLを同定に
            #   渡すと関所は通してしまう。★別の縛りとして見る★
            _keep_idst = _IDENTITY_SELFTEST["on"]   # ★保存値へ戻す★
            _IDENTITY_SELFTEST["on"] = False   # ★ここだけ本番と同じ扱い★
            try:
                _calls = []
                _keep_g = _nw._get
                _nw._get = lambda u, timeout=20: (_calls.append(u), "")[1]
                try:
                    _r_ok = identity_url_problem(
                        "https://p-town.dmm.com/machines/5049")
                    _r_ch = identity_url_problem("https://chonborista.com/slot/x/")
                    _r_na = identity_url_problem("https://nana-press.com/kaiseki/x/")
                    _r_mk = identity_url_problem("https://m.example/products/slot/x/")
                    _r_pw = identity_url_problem(
                        "https://www.p-world.co.jp/machine/database/1")
                    _v = verify_official("試験機", "https://chonborista.com/slot/x/", "m")
                finally:
                    _nw._get = _keep_g
                t("★★同定に使えるのはDMMの機種ページだけ★★"
                  "（材料として通信を許した先でも、機種の正体は決めさせない）",
                  _r_ok == "" and _r_ch and _r_na and _r_mk and _r_pw)
                t("★★止まる前に取りに行かない★★（通信の前に断る）",
                  _calls == [] and bool(_blocking(_v["problems"])))
                t("　P-WORLDのURLは理由も規約だと分かる", "規約" in _r_pw)
            finally:
                _IDENTITY_SELFTEST["on"] = _keep_idst
            # ★コミット文に書く区分★（2026-08-05・Codex99回目）
            t("　コミット文の区分: 実データから決まった区分を返す",
              _machine_class(sorted(
                  m["slug"] for m in _sj.read_json(
                      os.path.join(BASE, "assets/data/machines.json"),
                      expect=(dict, list)))[0]) in (
                  "LEGACY_COMPLETE", "LEGACY_PREVIEW",
                  "AUTO_INDEXABLE", "AUTO_PENDING"))
            # ★本番の一覧は読むだけ★（書き換えない・依頼157のP1）
            import io as _io
            _real_ms = os.path.join(_tmpdir, "machines_for_test.json")
            _keep_mp = globals()["MACHINES_PATH"]
            globals()["MACHINES_PATH"] = _real_ms
            try:
                _io.open(_real_ms, "w", encoding="utf-8").write(json.dumps(
                    [{"slug": "t1", "publication_policy": "page-decision/v1",
                      "page_decision": {"schema_version": "page-decision/v1",
                                        "indexable": False}}],
                    ensure_ascii=False))
                t("　コミット文の区分: 知らないslugは区分不明",
                  _machine_class("nothing") == "区分不明")
                _io.open(_real_ms, "w", encoding="utf-8").write("{壊れた")
                t("★★コミット文の区分: 壊れていても止めず区分不明にする★★",
                  _machine_class("t1") == "区分不明")
            finally:
                globals()["MACHINES_PATH"] = _keep_mp
            _nw.CATALOGS = real_cats
        finally:
            _nw._get, _mc.page_is_machine = real_get, real_page
    finally:
        _di.find, _sl.read_page, _mc.lookup = real_find, real_read, real_lookup
        _fp.fetch = real_fetch
        _lc.check = real_lc
        _pend.STORE = real_store
        globals()["PUSH_PENDING"] = real_mark
        globals()["_record_issue"] = real_ledger
        globals()["_log"] = real_log
        __import__("shutil").rmtree(_tmpdir, ignore_errors=True)

    # ★★回数の記録は、どの終わり方でもちょうど1回★★（2026-08-16・依頼223）
    #   包み（main）を消したり、finally を外したりする退行を捕まえる。
    #   ★本物のログにも通信にも触らない★＝中身とログを偽物へ差し替える。
    _keep_log = globals()["_log"]
    _keep_inner = globals()["_main"]
    _keep_argv = list(sys.argv)
    _lines = []
    try:
        globals()["_log"] = lambda m: _lines.append(str(m))

        def _count(argv, inner):
            _lines.clear()
            sys.argv = ["x"] + list(argv)
            globals()["_main"] = inner
            try:
                main()
            except Exception:                    # noqa: BLE001
                pass
            return len([x for x in _lines if "取りに行った回数" in x])

        _ok_n = _count([], lambda: 0)
        _ret_n = _count([], lambda: 3)

        class _Boom(Exception):
            pass

        _raised = {"got": None}

        def _boom():
            raise _Boom("わざと")

        _lines.clear()
        sys.argv = ["x"]
        globals()["_main"] = _boom
        try:
            main()
        except _Boom as e:
            _raised["got"] = str(e)
        _exc_n = len([x for x in _lines if "取りに行った回数" in x])
        _self_n = _count(["--selftest"], lambda: 0)
        t("★★回数の記録は、どの終わり方でもちょうど1回★★"
          "（正常・途中で返る・例外）",
          _ok_n == 1 and _ret_n == 1 and _exc_n == 1)
        t("★★例外はそのまま外へ出す★★（記録のために握りつぶさない）",
          _raised["got"] == "わざと")
        t("★★自己試験では本番の記録を書かない★★",
          _self_n == 0)
        # ★はじめに持ち分を0へ戻してから数える★（依頼223）
        #   戻さないと、前の実行のぶんが混ざって実数が分からない。
        import new_machine_watch as _nwt
        _nwt.FETCH_BUDGET["used"] = 99
        _count([], lambda: 0)
        t("★★実行のはじめに、取りに行った回数を0へ戻す★★"
          "（前の実行のぶんが混ざらない）",
          _nwt.FETCH_BUDGET["used"] == 0)
    finally:
        globals()["_log"] = _keep_log
        globals()["_main"] = _keep_inner
        sys.argv = _keep_argv

    # ★★2AIだけが答える項目でも、新台追加が止まらない★★
    #   （2026-08-24・Codexの4回目の指摘＝実際に KeyError を再現した）
    t("★★2AIだけが答える項目の表示名を作れる★★"
      "／★以前は KeyError で新台追加そのものが止まっていた★",
      field_label("checker_ceiling") == "早見表に使う天井")
    t("　いままでどおりの項目も同じ名前で出る",
      field_label("payout_range") == _sl.FIELDS["payout_range"]["jp"])
    t("　知らない項目でも止まらず、分かる形で出す（黙って消さない）",
      field_label("zzz_unknown") == "zzz_unknown（名前が未登録）")

    # ★★再検証が本番経路に繋がっている★★（2026-08-24・Codexの8回目）
    #   ★作っただけで呼ばれていない★を防ぐ（今日それを名簿でやった）。
    t("★★公開直前の再検証を、本番の経路から呼んでいる★★"
      "／★作っただけで繋がっていない、をやらない★",
      "_cv.reverify(" in inspect.getsource(run_one))
    # ★★2AIへ回すぶんを受け取っているか★★（2026-09-08・台帳#585）
    #   ★`detail=True` で呼ばないと review が黙って消える★（罠③＝
    #     関所を作っても、通り道に繋がなければ一度も働かない）
    # ★★2AIへ渡す読む先は、その機種のページ全部★★（2026-09-08）
    #   ★直す前は本体のURLを1本渡すだけだった★ので、
    #   狙い目・期待値・ヤメ時（＝名鑑によっては下位ページにしかない）が
    #   読まれず、「当サイトの狙い目」が全機種で空欄のままだった。
    class _PgU:
        def __init__(self, html):
            self.cleaned_html = html

    _u_nana = "https://nana-press.com/kaiseki/machine/9999/"
    _html_u = ('<a href="https://nana-press.com/kaiseki/machine/9999/11/">a</a>'
               '<a href="https://nana-press.com/kaiseki/machine/9999/12/">b</a>')
    _logs_u = []
    _all_u, _bad_u0 = _collect_all_urls([_u_nana], {_u_nana: _PgU(_html_u)},
                                        log=_logs_u.append)
    t("★★読む先に、その機種の下位ページが入る★★"
      "（★本体だけだと狙い目・期待値・ヤメ時を読み落とす★）",
      len(_all_u) == 3 and _u_nana in _all_u
      and "https://nana-press.com/kaiseki/machine/9999/11/" in _all_u)
    t("　本体のURLは必ず残る（下位に置き換えない）", _all_u[0] == _u_nana)
    # ★下位ページを持たない名鑑では何も足さない★
    _u_ch = "https://chonborista.com/slot/sammy-slot/1/"
    t("　下位ページを持たない名鑑では、何も足さない（誤検知しない）",
      _collect_all_urls([_u_ch], {_u_ch: _PgU(_html_u)}, log=None)[0] == [_u_ch])
    # ★本文が無ければ何もしない（落ちない）★
    t("　本文が取れていないURLでも落ちない",
      _collect_all_urls([_u_nana], {}, log=None)[0] == [_u_nana])
    # ★★読めなかったら黙って進まない★★（対照実験）
    import page_corpus as _pcU
    _keep_su = _pcU.sub_urls
    try:
        _pcU.sub_urls = lambda c, u, h, **k: (
            ([], "決まりが読めません（試験）") if _pcU.machine_id(c, u)
            else ([], ""))
        _logs_bad = []
        _bad_u, _bad_why = _collect_all_urls(
            [_u_nana], {_u_nana: _PgU(_html_u)}, log=_logs_bad.append)
    finally:
        _pcU.sub_urls = _keep_su
    t("★★下位ページの一覧が読めなかったら、必ず残す★★"
      "（★黙って進むと、狙い目の載ったページを丸ごと落とす★）",
      _bad_u == [_u_nana]
      and [x for x in _bad_why if "全部は並べられませんでした" in x])
    # ★★読めていないことが2AIへの問いに出るか★★（Codexの指摘5）
    #   ★出ないと「全部読んだ前提」で判断させてしまう★
    # ★★上限を超えたときを、通しで確かめる★★（2026-09-08・Codexの提案）
    #   ★`page_corpus` は上限を超えると「途中まで読ませない」ために空を返す★。
    #   そのとき呼ぶ側が黙って本体だけで進めると、安全策が無効になる。
    #   ★通しで見る★＝81本を渡し、最終的な問いまで確かめる。
    _many_html = "".join(
        '<a href="https://nana-press.com/kaiseki/machine/9999/%d/">x</a>' % i
        for i in range(81))
    _over_u, _over_bad = _collect_all_urls(
        [_u_nana], {_u_nana: _PgU(_many_html)}, log=None)
    t("★★下位ページが上限を超えたら、本体だけで進めて良しとしない★★"
      "（★『途中まで読ませない』という安全策を、呼ぶ側が無効にしていた★）",
      _over_u == [_u_nana] and _over_bad)
    _over_q = _ba.unresolved_questions(
        list(_over_bad) + ["天井: 記述はあるが採れませんでした"],
        _over_u, complete=not _over_bad)
    t("★★上限超過のときの問いは『全部ではない』と言う★★",
      _over_q and "読む先が全部ではありません" in _over_q[0])
    t("★★そのとき『読む先（全部）』とは絶対に書かない★★"
      "（★同じ問いの中で矛盾すると、2AIが探すのをやめる★）",
      _over_q and "読む先（全部）" not in _over_q[0])
    # ★そろっているときは「全部」と書く（対照）★
    _ok_q = _ba.unresolved_questions(
        ["天井: 記述はあるが採れませんでした"], [_u_nana], complete=True)
    t("　（対照）そろっているときは「読む先（全部）」と書く",
      _ok_q and "読む先（全部）" in _ok_q[0]
      and "全部ではありません" not in _ok_q[0])
    # ★★「全部そろった」の判定が、本番の配線で正しいか★★
    #   （2026-09-08・Codexの指摘1）
    #   ★`_collect_all_urls` は失敗しても本体URLは返す★ので、
    #   「URLが1本でもあれば全部」と数えると、
    #   本文なし・上限超過・設定読取失敗でも「読む先（全部）」という嘘が出る。
    #   ★試験が自分で計算すると、この配線を一度も通らない★（罠③）ので、
    #   本番のソースが「失敗が無いこと」で決めているかを見る。
    t("★★『全部そろった』は、失敗が1件も無いときだけ★★"
      "（★URLの本数で決めると、上限超過でも『全部』という嘘が出る★）",
      # ★包みではなく中身を見る★（2026-09-08・Codexの指摘）
      #   `gather` は用途を名乗るための包みで、判定は `_gather` にある。
      'got["all_urls_complete"] = not _url_bad and not got.get("unread")'
      in inspect.getsource(_gather))
    t("★読めていないことが、2AIへの問いに出る★",
      [q for q in _ba.unresolved_questions(_bad_why, [_u_nana])
       if "読む先が全部ではありません" in q])
    t("　（対照）ふつうの時はその知らせを出さない"
      "＝名鑑を順に当てる都合の失敗まで報告しない",
      not [x for x in _logs_u if "読めません" in x])
    t("★出典の再確認を `detail=True` で呼んでいる★"
      "（★これが無いと review が黙って消える★）",
      "detail=True" in inspect.getsource(run_one))
    t("★2AIへ回すぶんを、質問として `ask_2ai` へ足している★"
      "（★呼ぶ引数まで見る＝空に差し替えても気づく★）",
      'out["ask_2ai"] += review_questions(_rv_review)'
      in inspect.getsource(run_one))
    t("★★引用か根拠が消えた値は、初公開で材料から外す★★（2026-11-24・Codexの指摘1）"
      "（★呼ぶ引数まで見る＝空に差し替えても気づく★）",
      '_added = _cv.merge_into(mat, out["slug"], skip=_rv_gone, rows=_rvd.get("rows"))'
      in inspect.getsource(run_one)
      and '_rv_gone = list(_rvd.get("gone") or [])' in inspect.getsource(run_one))
    t("★★合流0件なら、使わない控えの問題で公開を止めない（ログに残すだけ）★★"
      "（Codexの6回目の指摘1）",
      '        _rv_bad = _cv.used_invalid(_rvd, _added)' in inspect.getsource(run_one)
      and '        _rvd = dict(_rvd, invalid=_rv_bad)' in inspect.getsource(run_one))
    t("★★取り消しは項目だけ（--field を省くと全部消える）と問いに書く★★（Codexの指摘3）"
      "（命令そのものは reverify が機種と項目から作る＝confirmed_values の試験）",
      "--field を省くと機種の確定値が全部消える"
      in "".join(review_questions(["zzz_a / ceiling: 出典のページが変わり"])))
    # ★関数そのものを直接呼んで確かめる★（罠③＝表示の道と別に置く）
    t("★引用の周りが変わったものは、そのまま質問になる★",
      len(review_questions(["a / ceiling: 引用の周りが変わっています"])) == 1
      and "引用の周りが変わっています"
      in review_questions(["a / ceiling: 引用の周りが変わっています"])[0]
      and "判断してください"
      in review_questions(["a / ceiling: 引用の周りが変わっています"])[0])
    t("　★件数ぶん作る★（1件だけ作って残りを捨てない）",
      len(review_questions(["x", "y", "z"])) == 3)
    t("　無ければ何も作らない", review_questions([]) == []
      and review_questions(None) == [])
    # ★★通しで確かめる★★（2026-09-08・Codexの指摘）
    #   ★関数を直接呼ぶ試験とソースの逐語だけでは、
    #     「受け取っている」ことを一度も動かして確かめていない★（罠③）。
    #   `reverify` を「reviewを3件返す」偽物にして `run_one` を通し、
    #   `ask_2ai` に3件とも届くかを見る。
    #   ★3件にする★＝先頭1件だけ残す壊し方も落とせる。
    _e2e = _review_reaches_ask()
    t("★★出典の再確認が2AIへ回したものが、その晩の問いに届く★★"
      "（★届かないと、確定値が使えないまま毎晩黙って繰り返す★・台帳#585）",
      _e2e is True)
    t("　（前提）通しの試験が本当に走っている"
      "／★走っていなければ、上は何も試していない★",
      _e2e is not None)

    # ★★控えが読めないときは新台を作らない★★（2026-08-24・Codexの6回目）
    #   ★直す前は「問題」に足すだけで停止条件に入っていなかった★ので、
    #   2AIが確定させた値が抜けた記事が、黙って世に出た。
    t("★★控えを読めないときは止まる★★"
      "／★2AIの値が抜けた記事を黙って公開しない★",
      blocking_problems(["CONFIRMED_VALUES_UNREADABLE: 2AIの確定値を読めません"]))
    t("　（対照）ふつうの問題では止めない",
      not blocking_problems(["ただのお知らせ"]))

    # ★★止めた理由の符丁が、いちばん無害な理由に落ちない★★
    #   （2026-08-24の夜・台帳#474。★見張りが2晩、本当の理由を隠していた★）
    t("★★公開直前の監査で止まったら、その符丁になる★★"
      "／★材料の注意書きに先に当たると、見張りが無害な理由を報告する★",
      _blocker_code({
          "blocked": ["公開できませんでした: サイト監査: "
                      "46_ポチポチくんの案内と飛び先: 1件 dmm_5089"],
          "problems": ["型式名がまだどの名鑑にも載っていません",
                       "天井: 取れません"]}) == "BLOCKED_BY_SITE_AUDIT")
    t("　材料だけで止まった時は、いままでどおりの符丁",
      _blocker_code({"blocked": [],
                     "problems": ["型式名がまだどの名鑑にも載っていません"]})
      == "MODEL_CODE_MISSING")
    t("　止まっていなければ符丁は空",
      _blocker_code({"blocked": [], "problems": []}) == "")
    t("　どれにも当たらなければ OTHER",
      _blocker_code({"blocked": ["よく分からない理由"]}) == "OTHER")

    # ★★通信には必ず時間制限★★（2026-08-25・Codexの25回目）
    #   ★制限が無いと、固まったときに例外も戻り値も出ず、
    #     終了の記録すら残らない★＝ロックが延びて朝の更新タスクまで止まる。
    #   ★字面ではなく、実際に呼ばれた引数を見る★
    import inspect as _insp25
    _src25 = _insp25.getsource(push_after_publish)
    t("★★push先の確認にも時間制限がある★★"
      "／★git push には前から付いていたのに、ここだけ無かった★",
      "timeout=NET_TIMEOUT" in _src25
      and "ls-remote" in _src25)
    t("　取り直し（fetch）にも時間制限がある",
      _src25.count("timeout=NET_TIMEOUT") >= 2)
    _spy25 = []
    _real_run25 = subprocess.run
    _real_lock25 = lock_still_mine

    # ★★止めるのは「通信するもの」だけ★★（2026-08-25・自分で踏んだ）
    #   ★はじめは subprocess.run を丸ごと止めた★ので、
    #   `git rev-parse HEAD` のようなローカルの処理まで例外になり、
    #   **通信まで一度も届かずに落ちていた**
    #   ＝「止まった」ように見えて、何も試していない。
    _NET25 = ("ls-remote", "fetch", "push")

    def _fake_run25(args, **kw):
        _a = [str(x) for x in args]
        # ★★関所は「通った」ことにする★★（2026-08-25・自分で踏んだ）
        #   ★直す前は本物の関所を通していた★ので、
        #   手元に未コミットの変更があると**そこで先に止まり**、
        #   通信まで一度も届かなかった。
        #   ＝★手元の汚れ具合で結果が変わる試験★（CIでは通り、手元では落ちる）。
        #   ここで見たいのは「通信が固まったとき」だけなので、関所は素通しにする。
        if any("prepush_gate" in x for x in _a):
            return subprocess.CompletedProcess(args, 0, "", "")
        if not any(x in _a for x in _NET25):
            return _real_run25(args, **kw)     # ローカルはそのまま通す
        _spy25.append((tuple(_a[:2]), kw.get("timeout")))
        raise subprocess.TimeoutExpired(args, kw.get("timeout") or 0)

    try:
        # ★ロックの確認で手前から返らないようにする★
        #   ここを通さないと、通信まで一度も届かず
        #   **何も試していないのに緑になる**（2026-08-25・自分で踏んだ）
        globals()["lock_still_mine"] = lambda *a, **k: []
        subprocess.run = _fake_run25
        _out25 = push_after_publish("zzz_timeout_test", already_committed=True)
    except Exception as _e25:                                # noqa: BLE001
        _out25 = [f"例外: {type(_e25).__name__}"]
    finally:
        subprocess.run = _real_run25
        globals()["lock_still_mine"] = _real_lock25
    t("★★通信が固まっても、理由を返して終わる★★"
      "／★黙って止まり続けると、朝の更新タスクまで巻き添えになる★",
      any("打ち切り" in str(x) or "確かめられません" in str(x)
          for x in (_out25 or [])))
    t("　実際に時間制限つきで呼んでいる",
      any(tm for _a, tm in _spy25))

    ng = [n for n, ok in results if not ok]
    # ★控えの置き場を元へ戻す★（試験のあとに本番へ影響を残さない）
    _mic.STORE = _mic_keep_store

    print(f"{nl}{len(results) - len(ng)}/{len(results)} 合格")
    if ng:
        print("失敗:", ng)
    return 1 if ng else 0


def main() -> int:
    """★取りに行った回数を、実行のどこで終わっても必ず残す★

    （2026-08-16・依頼221の指摘2）
    前は巡回の直後に記録していたので、**回数の大半を占める材料探し
    （1機種あたり213回）が入らず**、`--name` の経路には記録が無かった。
    """
    # ★自己試験は本番のログに混ぜない★（2026-08-16・依頼222の指摘1）
    #   selftest は自分でログを差し替えて、戻してから返る。そのあとに
    #   ここで書くと**本物のログへ書いてしまう**（既存の保護を私が壊した）。
    _is_selftest = "--selftest" in (sys.argv[1:] or [])
    _nw.budget_reset()
    try:
        return _main()
    finally:
        if not _is_selftest:
            _log(f"取りに行った回数: {_nw.FETCH_BUDGET['used']} 回"
                 f"（上限 {_nw.FETCH_BUDGET['limit']} 回 / 転送 "
                 f"{_nw.FETCH_COUNT.get('redirect', 0)} 回 / 控えで済んだ "
                 f"{_nw.FETCH_COUNT.get('cached', 0)} 回）")


def _main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--apply", action="store_true", help="実際に書き込む")
    ap.add_argument("--ctx", help="task_lock の CTX パス（--apply に必須）")
    ap.add_argument("--scheduled", action="store_true",
                    help="無人タスクからの実行（決まった時間帯の外では"
                         "新しい機種に着手しない）")
    ap.add_argument("--name", help="1機種だけ試す：正式名称")
    ap.add_argument("--baseline-titles", action="store_true",
                    help="既知URL全部の題を一度だけ控える（すり替え検知の基準）")
    ap.add_argument("--official-url", dest="official_url")
    ap.add_argument("--maker")
    # ★P-WORLDのURLを手で渡すときは、メーカーの表示名も名乗る★
    #   （2026-08-13・依頼170のP2）待ち行列を通らないので覚えた値が無く、
    #   同じ内部IDにぶら下がる別名のどれでも通ってしまう。
    ap.add_argument("--expect-maker", dest="expect_maker", default="",
                    help="P-WORLDの機種ページに出るメーカー名（例: ミズホ）")
    ap.add_argument("--release", default="")
    args = ap.parse_args()
    if args.selftest:
        # ★印は必ず元へ戻す★（2026-08-16・依頼218の指摘3）
        #   例外で抜けたときに真のまま残ると、同じ手続きの中で
        #   **本番の同定が縛りを見ないまま通ってしまう**。
        _keep_id = _IDENTITY_SELFTEST["on"]
        _IDENTITY_SELFTEST["on"] = True   # ★試験は架空のURLを使う★
        try:
            return selftest()
        finally:
            _IDENTITY_SELFTEST["on"] = _keep_id

    if args.baseline_titles:
        return baseline_titles()

    if args.apply and not args.ctx:
        print("★--apply には --ctx（ロックのCTXパス）が必要です★")
        return 1
    if args.apply:
        r = _run_capped(
            [sys.executable, os.path.join(BASE, "scripts", "task_lock.py"),
             "check", "--ctx", args.ctx], capture_output=True, text=True,
            encoding="utf-8", errors="replace")
        if r.returncode != 0:
            print("★ロックを持っていません → 何も書かずに終了します★")
            return 1
        # ★★処理中もロックの生存信号を打ち続ける★★（2026-08-11・台帳#269）
        #   起動時に1回 check するだけだったので、見張り（11社・実測10分超）や
        #   1機種の処理が長引くと**30分でロックを奪われ**、5:05の更新タスクと
        #   同時に同じファイルを触りうる状態だった。
        #   ★打てなくなったら書かない★＝失敗を覚えておき、書く直前に見る。
        _hb_stop = threading.Event()

        def _heartbeat():
            while not _hb_stop.wait(300):        # 5分ごと
              try:                               # noqa: E111
                h = _run_capped(
                    [sys.executable,
                     os.path.join(BASE, "scripts", "task_lock.py"),
                     "heartbeat", "--ctx", args.ctx],
                    capture_output=True, text=True,
                    encoding="utf-8", errors="replace")
                if h.returncode != 0:
                    _LOCK_LOST.append((h.stderr or h.stdout or "")[:200])
                    return                      # 失ったら打ち続けない
              except Exception as e:             # noqa: BLE001,E111
                # ★糸だけ黙って死なせない★（印が立たないと書けてしまう）
                _LOCK_LOST.append(f"生存信号を打てません: {type(e).__name__}: {e}")
                return

        os.environ["UCHIDOKORO_LOCK_CTX"] = args.ctx
        threading.Thread(target=_heartbeat, daemon=True).start()
        # ★task_guard も必ず通す★（Codex指摘4・通していなかった）
        # ★1日1機種の枠は「書く直前」に使う★（2026-07-31・Codex19回目）
        #   ここで先に使うと、--maker を書き忘れただけでその日の枠が消え、
        #   正しい別の機種を公開できなくなる。run_one の before_write に任せる。
        pass

    # ★出せていない公開を、どの経路より先に片付ける★（2026-07-31・Codex20回目）
    #   直接指定の経路がこの手前にあったので、前の機種を出せないまま
    #   次の機種を書いてコミットでき、目印まで上書きしていた。
    # ★片付け（コミット・push）は --apply の時だけ★（2026-08-02・Codex25回目）
    #   以前は下見でもここを通っていたので、目印が残っていると
    #   **見るだけの実行がロックも持たずに公開（push）していた**。
    #   下見では目印の存在を知らせるだけにする。
    if args.apply:
        for x in retry_push_first():
            print("  ✗ " + x[:200])
            _log("  ✗ " + x[:300])
            return 1                       # ★片付くまで次へ進まない★
    elif os.path.isfile(PUSH_PENDING):
        print("★出せていない公開の目印があります（下見では触りません）。"
              "--apply の実行が先に片付けます★")

    # ★★締切は**無人の**全部の入口に掛ける★★（2026-08-11・依頼152の指摘③）
    #   ★手で流すときは締切を効かせない★＝人が見ているので時間帯で縛らない
    #     （依頼153の指摘③。要件は「無人の全入口」であって「全入口」ではない）
    #   以前は待ち行列のループの中だけで見ていたので、
    #   **--name の直接指定は締切を一度も通らなかった**（時間帯の外でも1機種作れた）。
    #   また通常の経路も、締切の外に起動すると見張りまで済ませてから止まっていた。
    #   ★未完了の公開の片付けだけは、ここより手前で済ませる★（復旧は時間帯に関係ない）
    if past_deadline(scheduled=args.scheduled):
        _log(f"  {NEW_MACHINE_START_HHMM}〜{NEW_MACHINE_DEADLINE_HHMM} の外なので"
             "新しい機種には着手しません（片付けだけ済ませました）")
        print(f"  ★{NEW_MACHINE_START_HHMM}〜{NEW_MACHINE_DEADLINE_HHMM} の外です"
              "→新しい機種には着手しません★")
        return 0

    if args.name:
        if not (args.official_url and args.maker):
            print("★--name と一緒に --official-url --maker が必要です★")
            return 1
        # ★P-WORLDのURLなら表示名を必ず名乗ってもらう★（依頼170のP2）
        # ★P-WORLDのURLは形が違っても気づく★（依頼171のP3）
        #   クエリや#付きだと見分けられず、案内が出ないまま後段で止まっていた。
        from urllib.parse import urlsplit as _usp
        _u = _usp(str(args.official_url or ""))
        _is_pw_host = (_u.hostname or "") in ("www.p-world.co.jp", "p-world.co.jp")
        if _is_pw_host and not _pw_machine_url(args.official_url):
            print("★P-WORLDのURLは余計なものを外して渡してください★"
                  "（正しい形: https://www.p-world.co.jp/machine/database/<機種ID>）"
                  f"／渡された値: {args.official_url}")
            return 1
        if _pw_machine_url(args.official_url) and not args.expect_maker:
            print("★P-WORLDのURLを手で渡すときは --expect-maker が要ります★"
                  "（機種ページに出るメーカー名。例: --expect-maker ミズホ）"
                  "／同じ系列の別名を見分けるために使います")
            return 1
        res = run_one(args.name, args.official_url, args.maker, args.release,
                      args.apply,
                      before_write=lambda: _claim_today(args.official_url,
                                                 args.scheduled),
                      expect_maker=args.expect_maker)
        # ★1機種だけ試す経路でも、公開したら最後まで通す★（Codex17回目）
        #   ここだけ push を呼んでいなかったので、手元に変更が残り、
        #   翌日の実行が「許していない変更がある」で止まっていた。
        push_ng = []
        if res.get("wrote"):
            push_ng = finish_publish(res)
            for x in push_ng:
                print("  ✗ " + x[:200])
                res.setdefault("problems", []).append(x)
        print(json.dumps({k: v for k, v in res.items() if k != "preview"},
                         ensure_ascii=False, indent=1))
        # ★出せていないなら成功にしない★（2026-07-31・Codex19回目）
        #   「手元には書いたが読者には届いていない」を成功として返していた。
        if push_ng:
            return 1
        return 0 if res.get("wrote") or not args.apply else 1

    apply_it = bool(args.apply)
    _log("★新台追加タスク 開始★" + ("（書き込みます）" if apply_it else "（下見）"))
    # ★前回が途中で終わっていないか、いちばん最初に知らせる★
    #   （2026-07-31・電源断→PC自動起動→翌日の実行、を再現して足した）
    #   見張りだけなら書き込まないので進んでよいが、
    #   **気づかないまま作業を続けてpushしてしまう**のが危ない。
    left = _pub.unfinished()
    # ★★試験用の目印（zzz_）なら、掃除してから進む★★（2026-10-02）
    #   自己試験は本物の場所に目印を置く（監査が別プロセスで本物のファイルを見るため）。
    #   試験の途中で止まると目印が残り、ここで毎晩止まって新台が永久に公開されなかった。
    #   ★本物の公開途中には触らない★（試験用の名前のときだけ）。
    if is_test_marker(left):
        _log(f"  試験用の公開途中の目印が残っていたので掃除します（{left.get('slug')}）")
        if apply_it:
            for _x in _pub.purge_test_residue(apply_it=True):
                _log(f"    掃除: {_x}")
        left = _pub.unfinished()
        if left:
            _log("  ★試験の残骸を戻しきれませんでした（人の変更と混ざっている）。目印は残しました★")
    if left:
        msg = (f"★前回の公開が途中で終わっています（{left.get('slug')} / "
               f"{left.get('started_at')}）★ "
               "`python scripts/publish_new_machine.py --recover --apply` で戻すまで、"
               "**公開もpushもしないでください**")
        _log(msg)
        print(msg)
        _record_issue("site", "structural", "MATERIAL", "PUBLISH_UNFINISHED",
                "前回の公開が途中で終わっています",
                f"{left.get('slug')} / {left.get('started_at')} / "
                "--recover --apply で戻してください")
        # ★書き込む日はここで終わる★（2026-07-31・Codex19回目）
        #   そのまま進むと、公開部が途中状態を理由に断り、
        #   その理由は「やり直す価値なし」に当たるので、
        #   **公開できるはずの機種が待ち行列から捨てられていた**。
        if apply_it:
            _log("★戻すまで進みません（--recover --apply で戻してください）★")
            return 1
    # ★入口はDMMの導入カレンダー一本★（2026-08-16・台帳#376）
    #   メーカー公式11社の一覧を見張る仕組み（discover）は
    #   2026-08-12に止め、2026-08-16に**削除**した。
    #   ★止めたまま残さない★＝残すと「まだ生きている」と誤読される
    #   （実際に、移行の作業中に誤って「メーカー公式の規約確認が要る」と
    #     報告してしまった）。戻したくなったらgitの履歴から取る。
    d = discover_calendar(persist=apply_it)
    for x in d["first_time"]:
        print("初回として記録:", x)
    # ★見つけたが記事にできていない機種を、必ず待ち行列に入れる★
    # ★候補は discover() の中で、seen を書く前に待ち行列へ入れてある★
    pend = _pend.load()
    # ★下見は待ち行列・台帳を変えない★（2026-08-02・Codex28回目）
    #   見るだけの実行が60日打ち切り・台帳送り・試行記録を進めてしまうと、
    #   将来公開できる機種が自動経路から外れる。
    if not apply_it:
        would = [it for it in pend["items"].values()
                 if _pend.waited_days(it) >= _pend.GIVE_UP_DAYS
                 and int(it.get("runs", 0)) >= 1]
        if would:
            print(f"（下見）60日超えの待ち {len(would)} 件は --apply の実行が処理します")
    # ★DMMに載らないまま導入日を過ぎた機種を、一度だけ台帳へ★
    #   （2026-08-16・依頼213／Codexの助言どおり「巡回のあと・記事づくりの前」）
    #   ここなら「その晩の巡回でも結び付かなかった」と確定している。
    #   ★控えは消さない★＝あとから載れば自動の経路へ戻せる。
    for it in (_pend.calendar_missing_due(pend) if apply_it else []):
        if _record_issue("site", "structural", "MATERIAL", "DMM_CALENDAR_MISSING",
                   "導入日を過ぎてもDMMのカレンダーに載りません",
                   f"{it['name']} / 登場 {it.get('release', '')} / "
                   f"見つけた日 {it.get('first_seen', '')} / "
                   f"移行前のURL: {it.get('legacy_url', '')} / "
                   "★控えは残してあります（載れば自動で結び直します）★"):
            # ★台帳に残せた時だけ「知らせた」ことにする★
            #   残せないまま印を付けると、二度と知らせない機種になる。
            it["calendar_missing_reported_at"] = _pend._today()
            _pend.save(pend)
            _log(f"  ★DMMに載らないまま導入日を過ぎました: {it['name']}★")
        else:
            _log(f"  DMM未掲載を台帳に残せませんでした（明晩また知らせます）"
                 f": {it['name']}")
    # ★待ちすぎた分は黙って消さず、台帳に残す★
    # ★★打ち切る候補は、その場でDMMを取り直してから決める★★
    #   （2026-10-02・Codex review202）＝前に確かめた日付のまま外すと、
    #   そのあと延期・未定になった機種が消える。取り直せたものだけが
    #   give_up() の「その日に確かめた」を満たす。
    # ★★外した機種を、30日ごとに1回だけ待ち行列へ戻す★★（2026-11-10・運営者「更新されないページ他にもないの？」）＝
    #   直す前は外したら二度と拾わず、あとから解析が出ても記事にならなかった。
    #   ★もう記事がある機種は戻さない★（控えから消す）。
    if apply_it:
        _have = {str(m.get("slug")) for m in _sj.read_rows(MACHINES_PATH)}
        for _back in _pend.revive(pend):
            if f"dmm_{_back.get('source_machine_id')}" in _have:
                pend["items"].pop(_back["queue_id"], None)
                _log(f"  外した機種はもう記事になっていたので、控えから消しました: {_back['name']}")
                continue
            _log(f"  外した機種を、もう一度試すため待ち行列へ戻しました: {_back['name']}"
                 f"（導入日 {_pend.release_of(_back)}）")
    if apply_it:
        for _cand in [x for x in pend["items"].values() if _pend.would_give_up(x)]:
            try:
                fill_missing(_cand)
            except Exception as e:        # noqa: BLE001
                _log(f"  打ち切りの前に導入日を取り直せませんでした（外しません）: {e}")
    for it in (_pend.give_up(pend) if apply_it else []):
        # ★試し直して、また外したものは別の符丁★（朝の点検が🟡に数えるのは初めて外した分だけ＝毎月鳴らさない）
        _gu_code = "PENDING_RETRY_GAVE_UP" if it.get("revived_at") else "PENDING_GAVE_UP"
        if not _record_issue("site", "structural", "MATERIAL", _gu_code,
                       f"導入日から{_pend.GIVE_UP_DAYS}日たっても記事にできませんでした",
                       f"{it['name']} / {it.get('identity_url', '')} / "
                       f"直近の理由: {it.get('last_reason', '')}"):
            # ★台帳に残せなかったら行列へ戻す★（2026-07-31・Codex20回目）
            #   give_up() は返す前に外してしまうので、そのまま保存すると
            #   **待ち行列にも台帳にも無い機種**になる。
            pend["items"][it["queue_id"]] = it
            pend.get("gave_up", {}).pop(it["queue_id"], None)
            _log(f"  ログに残せなかったので待ち行列に戻しました: {it['name']}")
            continue
        print(f"  ★導入日から{_pend.GIVE_UP_DAYS}日たっても記事にできませんでした: {it['name']}★")
    if apply_it:
        _pend.save(pend)                  # ★下見は古い姿を書き戻さない★（Codex30回目）
    print(f"新台候補: {len(d['candidates'])} 件 / 確認が要る: {len(d['problems'])} 件")
    # ★「新台なし」とは言わない★ 見られた社に限った話であることを必ず書く
    print(f"  正常に見られたメーカー: {len(d['watched'])} 社"
          + (f"（{', '.join(d['watched'])}）" if d["watched"] else ""))
    if d["not_watched"]:
        print(f"  ★見られていないメーカー: {', '.join(d['not_watched'])}★"
              "（この社の新台は検出できていません）")
    for c in d["candidates"]:
        print(f"  ★{c['official_name']}（{c['maker']}／{(c['release'] or {}).get('value')}）")
        print(f"    {c['url']}")
    for p in d["problems"]:
        print("  ✗ " + p[:150])
    waiting = _pend.due(pend)
    print(f"  記事にできず待っている新台: {len(waiting)} 件")
    for it in waiting[:10]:
        print(f"    {it['release']} {it['name'][:34]}"
              f"（{_pend.waited_days(it)}日待ち）{it.get('last_reason', '')[:40]}")

    # ★★ここから実際に機種を進める★★（2026-07-31・Codex16〜18回目）
    #   以前はここで終わっていたので、無人で動かしても永久に記事にならなかった。
    #   さらに1件しか見ていなかったので、その1件が詰まると後ろが全部止まっていた。
    for work in pick_work(pend):
        # ★件数ではなく時刻で区切る★（2026-08-07・運営者決定）
        #   5:05の更新タスクをロック待ちにしないため。
        #   いま処理中の機種は最後まで通す（ここは着手の前）。
        if past_deadline(scheduled=args.scheduled):
            _log(f"  {NEW_MACHINE_DEADLINE_HHMM} を過ぎたので"
                 "新しい機種には着手しません（残りは明晩）")
            print(f"  ★{NEW_MACHINE_DEADLINE_HHMM} を過ぎました→残りは明晩★")
            break
        work = fill_missing(work)
        # ★★今晩DMMの機種ページが無かった（404）行は、記事づくりへ進まない★★（2026-11-15）＝
        #   DMMが機種の番号を振り直すと古い行は毎晩404で、材料集めに5分ずつ使って失敗していた。
        #   ★外す・まとめるは機械が決めない★＝ループのあとで2AIへの問いにする（pending_questions）。
        if _pend.page_gone_tonight(work):
            _log(f"  DMMの機種ページが無いので今晩は進めません（同じ機種か・消えたかは2AIに聞きます）: "
                 f"{work.get('name', '')} {work.get('identity_url', '')}")
            if apply_it:
                _pend.mark_tried(pend, work["queue_id"], "DMM_PAGE_GONE")
                _pend.save(pend)
            continue
        # ★使い回しの疑いは公開処理へ進めない★（2026-08-02・Codex41回目）
        #   検知（recheck）と公開の停止がつながっていなかった。
        if work.get("_name_conflict"):
            msg = (f"同じURLの機種名が変わりました（{work['name'][:30]} → "
                   f"{work['_name_conflict'][:30]}）")
            print("  ★止めました: " + msg)
            if apply_it:
                give_up_now(pend, work["queue_id"], work["identity_url"],
                            work["name"], [msg])
            else:
                print("（下見）--apply の実行が待ち行列から外します")
            continue
        # ★★DMMが導入日を「未定」と書いている機種は、今晩は記事づくりへ進まない★★
        #   （2026-10-02・Codex review200）＝進むと毎晩の取得と2AIを使い、
        #   本人性の確認で止まるだけで、後ろの機種が遅れる。
        #   ★名前の食い違いより後に見る★（review201）＝先に見ると食い違いが隠れる。
        # ★★延期と記録した機種ページの日付で付いた「未定」は、2AIが別のカレンダーの日付を正しいと決めていれば外す★★
        #   （Codex review437 の2＝取れない晩・発見が行を更新しない晩に、前の晩の印で確かめ済みの日付まで止めていた）
        if work.get("release_tbd") and _page_day_released(work):
            work.pop("release_tbd", None)
            _log("  " + ("機種ページの日付を2AIが正しいと決め直したので進めます"
                         if _page_day_confirmed(work) else
                         "機種ページの日付は2AIが延期と記録済みですが、カレンダーの日付を2AIが正しいと決めているので進めます")
                 + f": {work.get('name') or work['identity_url']}")
        if work.get("release_tbd"):
            _log(f"  導入日が未定なので今晩は進めません: "
                 f"{work.get('name') or work['identity_url']}")
            if apply_it:
                _pend.mark_tried(pend, work["queue_id"], "RELEASE_TBD")
                _pend.save(pend)
            continue
        # ★★機種ページの日付が正しいかを2AIへ聞いた晩は、答えを待つ★★（2026-12-21・Codex review434 の2）
        if _awaiting_page_day(work) or _page_day_held(work):
            _log(f"  機種ページの導入日 {work.get('asked_page_day') or work.get('page_release')} は2AIの答え待ちか延期と記録済みなので、今晩は進めません: "
                 f"{work.get('name') or work['identity_url']}")
            if apply_it:
                # ★答え待ちと、2AIが延期と記録済みを分ける★（代役 review448＝番兵は答え待ちだけを「続けて止まる」で知らせる）
                _pend.mark_tried(pend, work["queue_id"],
                                 "RELEASE_ASK_2AI" if _awaiting_page_day(work) else "RELEASE_TBD")
                _pend.save(pend)
            continue
        if not (work["name"] and work["maker"]):
            _log(f"  まだ記事にできません（名前かメーカーが取れない）: {work['identity_url']}")
            # ★早く抜けるときも試した日を残す★（残さないと毎晩ここで詰まる）
            if apply_it:
                # ★未定なら符丁を残す★（番兵が「待つのが正常」と分かるように）
                _pend.mark_tried(pend, work["queue_id"],
                                 "RELEASE_TBD" if work.get("release_tbd") else "")
                _pend.save(pend)
            continue
        _log(f"試す: {work['name']} / {work['maker']} / {work['release']}")
        # ★試したことを必ず残す★（残さないと同じものばかり選ばれる）
        # ★下見では残さない★（試行記録・巡回順を進めない・Codex28回目）
        # ★本人性確認で2AIに聞くかは、増やす前の回数で決める（Codex review438 の1）★
        #   ★新しく入った行には runs が無い＝0回★（None のまま渡すと、増やしたあとの値を読み直す・Codex review439 の2）
        _runs_before = work.get("runs") or 0
        if apply_it:
            _pend.mark_tried(pend, work["queue_id"])
            _pend.save(pend)
        # ★覚えた表示名と食い違ったことがあるなら、公開の前で止める★
        #   （2026-08-13・依頼171のP2）待ち行列に残すだけでは誰も見ない。
        #   ページが元の表示名へ戻っていると照合は通り、公開後に
        #   待ち行列ごと消えて**食い違いの記録が誰にも届かない**。
        # ★出典に合わせた欄を見る★（2026-08-16・依頼213の指摘5）
        #   DMMの控えなら dmm_maker_conflict を見る。片方だけ見ていると、
        #   DMM内で表示名が変わっても気づけない。
        _cfkey = ("dmm_maker"
                  if str(work.get("identity_source") or "") == "dmm"
                  else "pworld_maker")
        _cf = _maker_conflicts(work)
        if _cf:
            _t = (f"{work.get('name') or work['identity_url']}: "
                  "メーカーの表示名が途中で変わりました")
            _d = (f"覚えていた表示名: {_expect_maker(work)}\n"
                  f"あとから出てきた表示名: {'／'.join(_cf)}\n"
                  f"URL: {work['identity_url']}\n\n"
                  "★同じ機種か、別機種にURLが使い回されたのかを確かめてください★\n"
                  f"確かめたら、待ち行列の {_cfkey}_conflict を"
                  "消してください。")
            if apply_it and _record_issue(_slug_hint(work["identity_url"]), "structural",
                                    "MATERIAL", "MAKER_NAME_CONFLICT", _t, _d):
                _log(f"  ★表示名の食い違いを台帳へ上げました: "
                     f"{work['identity_url']}")
            else:
                _log(f"  ★表示名の食い違いがあります（台帳へ上げられません）"
                     f": {work['identity_url']}")
            print("  ★止めました: 表示名が途中で変わりました"
                  f"（{work['identity_url']}）")
            continue
        res = run_one(work["name"], work["identity_url"], work["maker"],
                      work["release"], apply_it,
                      release_is_cache=True,       # ★待ち行列の年月は控え★
                      before_write=lambda u=work["identity_url"]: _claim_today(
                          u, args.scheduled),
                      # ★最初に確かめたメーカーの表示名★（台帳#335の項目5）
                      #   ★出典に合わせて選ぶ★（2026-08-16・依頼213の指摘5）
                      #   DMMの控えにP-WORLD時代の表示名をぶつけると、
                      #   合っているのに食い違い扱いで止まる。
                      expect_maker=_expect_maker(work),
                      # ★どの控えを外すかはIDで渡す★（URLは変わりうる）
                      pending_id=work.get("queue_id", ""),
                      page_day_work=work, page_day_runs=_runs_before)
        for b in res.get("blocked") or []:
            print("  ★止めました: " + b[:150])
        # ★★止まった理由を、機種ごとに符丁で残す★★（2026-08-22・Codexの指摘）
        #   ★これが無くて起きたこと★＝5日連続で公開0件だったのに、
        #   毎日エラーなく完走していたので誰も気づかなかった。
        #   ★同じ理由で2回続いたら知らせる★のが主監視（add_machine_health）。
        #   ★自由文は入れない★＝文言を変えるたびに見張りが壊れるため、
        #   最初に見つかった符丁だけを残す。
        if apply_it and not res.get("wrote"):
            _pend.mark_blocked(pend, work.get("queue_id", ""),
                               _blocker_code(res))
            _pend.save(pend)
        if res.get("wrote"):
            ng = finish_publish(res, pend)
            for x in ng:
                print("  ✗ " + x[:200])
                _log("  ✗ " + x[:300])
            if ng:
                _record_issue("site", "structural", "MATERIAL", "PUSH_BLOCKED",
                        "公開はしたがpushできませんでした",
                        f"{res['slug']} / " + " / ".join(ng)[:1200])
            d["problems"] += ng
            if ng:
                # ★pushできなかった夜は続けない★（手元に未pushを残したまま
                #   次の機種を作ると、翌晩に2機種ぶんまとめてpushしようとして
                #   関所で止まる。2026-08-04に実害・台帳#225）
                _log("  pushできなかったので今夜はここまで")
                break
            # ★公開できても続ける★（2026-08-07・運営者決定）
            #   新台は導入日が決まっていて待てない。分かり次第そのまま作る。
            _log(f"  公開しました → 次の機種へ（{res['slug']}）")
            if apply_it:
                # ★公開できたので、止まっていた連続を切る★（2026-08-22）
                _pend.mark_unblocked(pend, work.get("queue_id", ""))
                _pend.save(pend)
            continue
        if any("今日の担当ではありません" in p for p in res.get("problems") or []):
            _log("  今日の担当ではありません → 今日はここまで")
            break
        # ★★2AIの答えを待つ機種は、永久に止めず待ち行列に残す★★（Codex review439 の1＝外すと翌晩の答え待ちに届かない）
        if _blocker_code(res) in ("RELEASE_ASK_2AI", "RELEASE_TBD", "RELEASE_HOLD"):
            continue
        # ★やり直しても変わらない理由なら、行列から出して後ろを通す★
        if res.get("blocked") and not retry_later(res["problems"]):
            if apply_it:
                give_up_now(pend, work["queue_id"], work["identity_url"],
                            work["name"], res["problems"])
            else:
                print("（下見）やり直しても変わらない理由です"
                      "（--apply の実行が台帳へ移します）: " + work["name"])
    pending_questions(pend)
    if d["problems"]:
        _record_issue("site", "structural", "MATERIAL", "WATCH_PROBLEM",
                "新台の見張りで確認が要る点が出ました",
                " / ".join(d["problems"])[:1500])
        _log(f"台帳に登録しました: 確認が要る{len(d['problems'])}件")
    _log(f"★新台追加タスク 終了★ 新台候補{len(d['candidates'])}件 "
         f"/ 待っている新台{len(waiting)}件 / 確認が要る{len(d['problems'])}件")
    return 1 if d["problems"] else 0


# ★中身を見に来たら元の関数を返す★（2026-08-16・依頼219）
#   囲みにしたので gather は薄い包みになった。試験や監査が中身を読むとき、
#   包みだけ見えると**守りが消えたように見える**（実際に試験が落ちた）。
gather.__wrapped__ = _gather


# ★中身を見に来たら元の関数を返す★（2026-08-16・依頼221）
#   回数の記録を実行全体で囲むため main を薄い包みにした。
#   試験や監査が中身を読むとき、包みだけ見えると守りが消えて見える。
main.__wrapped__ = _main


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except _sj.SafeJsonError as e:
        print(f"★入力データが読めません: {e}★")
        raise SystemExit(1)
    except Exception as e:
        print(f"★想定外の失敗 {type(e).__name__}: {e}★")
        raise SystemExit(1)
