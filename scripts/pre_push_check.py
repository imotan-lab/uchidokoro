# -*- coding: utf-8 -*-
"""pre_push_check.py — push の前に、忘れがちな検査を機械的に流す。

★なぜ要るか（2026-08-04）★
  記事データ（machine-details / machines.json）を触ると、文言の変化で
  台帳（ledger.json）のALLOWが外れ、その機種が公開対象から外れる。
  そのままpushすると **リハーサルCIが赤くなり、運営者にエラーメールが届く**。
  2026-07-31に6通、2026-08-04に4通。★2回とも「次から流す」と決めた直後に再発★
  なので、人の記憶ではなく**機械で止める**。

★何をするか★
  直前のコミット群で記事データが変わっていれば、
    - crosscheck_gates.py（公開ゲートと独立監査の突き合わせ）
    - audit_site.py（サイト構造監査）
  を流し、どちらかがNGなら**pushを止める**（終了コード1）。

使い方（gitのフックから呼ぶ）:
    python scripts/pre_push_check.py            # 変更の有無を自分で見て判断
    python scripts/pre_push_check.py --always   # 変更に関係なく流す
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import glob
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import local_paths as _lp        # noqa: E402

# ★★自分の出力は utf-8 に固定する★★（2026-08-28・★実際に push が全部止まった★）
#   ★何が起きたか★＝この関所は git のフックから呼ばれるので、
#   出力先が Windows の既定（cp932）になる。
#   検査は全部通っていたのに、結果の行に含まれる ✅ を書こうとして
#   UnicodeEncodeError で落ち、★終了コードが 1 になって push が拒否された★。
#   ＝「検査が通ったのに push できない」状態。しかも
#     読む側には「関所が止めた」ようにしか見えない。
#   ★これは罠⑪と同じ型★（ci_repro / mutation_check では対策済みだったが、
#     この関所は 2026-08-28 に作ったばかりで、同じ手当てが漏れていた）。
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:              # noqa: BLE001
        pass                       # ★書けなくても検査は続ける★

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# この形のファイルが変わっていたら、記事データを触ったとみなす
WATCH = ("assets/data/machine-details/", "assets/data/machines.json")


_CHANGED = None          # ★1回だけ確定して使い回す★
_RANGES = None           # ★今回 push する範囲★（git が標準入力で渡す）


def push_ranges(stdin_text: str) -> list:
    """★git が渡してくる「今回 push する参照と指紋」を読む★

    pre-push フックは1行につき
        <こちらの参照> <こちらの指紋> <向こうの参照> <向こうの指紋>
    を渡す。★向こうの指紋が全部ゼロ＝新しい枝★（相手にまだ無い）。
    ★こちらの指紋が全部ゼロ＝枝を消す★（送る中身は無い）。

    ★決め打ちの `origin/main..HEAD` をやめた理由★
      （2026-08-28・Codexの10回目の指摘3）
      ・別の枝・タグ・HEAD以外を送ると、検査の対象から外せた
      ・`origin/main` が無い環境では `HEAD~1..HEAD` に落ち、
        ★複数のコミットを送っても最後の1件しか見なかった★
    """
    zero = "0" * 40
    out = []
    for line in (stdin_text or "").splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        local_sha, remote_sha = parts[1], parts[3]
        if set(local_sha) == {"0"}:        # 枝を消す＝送る中身は無い
            continue
        if remote_sha.startswith(zero[:7]) and set(remote_sha) == {"0"}:
            out.append(local_sha)          # 新しい枝＝そのコミットまで全部
        else:
            out.append(f"{remote_sha}..{local_sha}")
    return out


_COMMITS = None
_GIT_FAILED = []          # ★gitに聞けなかったもの★（あれば push を止める）


def _git(*a):
    r = subprocess.run(["git"] + list(a), cwd=BASE, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        # ★★聞けなかった＝「無い」ではない★★（2026-08-28・Codexの13回目）
        #   ★直す前は None を「対象0件」と読んで続けていた★＝
        #   照合も変更ファイルの検査も記事の監査も**全部飛ばして push できた**。
        _GIT_FAILED.append(" ".join(a)[:80])
        return None
    return r.stdout


def git_unknown() -> list:
    """★gitに聞けなかったもの★（1つでもあれば push を止める）"""
    return list(_GIT_FAILED)


def push_commits() -> list:
    """★今回 push するコミット★（(指紋, 件名) の一覧・1回だけ決める）

    ★ここが唯一の出どころ★（2026-08-28・Codexの12回目）
      ★直す前は、変更ファイルの側だけ直して、照合の検査は
        `origin/main..HEAD` 決め打ちのままだった★＝同じ穴が残っていた。

    ★新しい枝は「先端の1コミット」ではない★（同・P1-b）
      実測＝`git show HEAD` は1件、範囲では5件。
      新しい枝の途中で記事を変えて、最後に無関係なコミットを置くと
      検査から外せた。→ ★どの遠隔にも無いコミットを全部★数える。
    """
    global _COMMITS
    if _COMMITS is not None:
        return _COMMITS
    out, seen = [], set()

    def _add(text):
        for line in (text or "").splitlines():
            sha, _, sub = line.strip().partition(" ")
            if sha and sha not in seen:
                seen.add(sha)
                out.append((sha, sub))

    rngs = list(_RANGES or [])
    if rngs:
        for rng in rngs:
            if ".." in rng:
                _add(_git("log", "--format=%H %s", rng))
            else:
                # ★新しい枝＝どの遠隔にも無いコミットを全部★
                got = _git("log", "--format=%H %s", rng, "--not", "--remotes")
                if got is None:
                    got = _git("log", "--format=%H %s", rng)
                _add(got)
    else:
        # ★標準入力が無いとき（手で動かしたとき）だけ、今までの見方★
        for rng in ("origin/main..HEAD", "HEAD~1..HEAD"):
            got = _git("log", "--format=%H %s", rng)
            if got is not None:
                _add(got)
                break
    _COMMITS = out
    return _COMMITS


def _changed_paths() -> list:
    """★今回 push するもので変わったファイル★（コミットの一覧から導く）"""
    global _CHANGED
    if _CHANGED is not None:
        return _CHANGED
    got = []
    for sha, _sub in push_commits():
        got += [x.strip() for x in
                (_git("show", "--name-only", "--format=", sha) or "").splitlines()
                if x.strip()]
    _CHANGED = sorted(set(got))
    return _CHANGED


def _warn_unreported() -> None:
    """Codexへ未報告のスクリプト変更があれば、pushの直前に知らせる。
    ★止めない★（当日中にpushする鉄則があるため）。目に入れるのが目的。
    """
    state = _lp.doc("last_codex_report.json")
    try:
        with open(state, encoding="utf-8") as fh:
            last = json.load(fh).get("commit")
    except Exception:                      # noqa: BLE001
        return
    if not last:
        return
    r = subprocess.run(["git", "log", "--oneline", f"{last}..HEAD", "--", "scripts/"],
                       cwd=BASE, capture_output=True)
    if r.returncode != 0:
        return
    lines = [x for x in r.stdout.decode("utf-8", "replace").splitlines() if x.strip()]
    if not lines:
        return
    print()
    print("★★Codexへ未報告のスクリプト変更が %d 件あります★★" % len(lines))
    for ln in lines[:5]:
        print("   " + ln[:100])
    print("   → 実コードを見せて報告し、"
          "python scripts/codex_reported.py --receipt <領収書> を実行してください")
    print("   （鉄則1b: 作ったら報告する。報告は運営者に言われる前にやる）")
    print()


# ★早見表（ハブ4ページ）が古くなり得る変更★（2026-09-01）
#   ★★中身だけでなく、作る側も入れる★★（Codexの指摘1）＝
#   直す前は材料のJSONだけ見ていたので、★ひな型・並べ方・区分の判定を
#   変えてページを作り直さなくても、点検が呼ばれなかった★。
#
#   machines.json      … 材料（load_rows が読む唯一のデータ）
#   scripts/hub_prose.json … 材料（ページの説明文）
#   build_hub_pages.py … 作る側そのもの
#   page_decision.py   … machine_class() を使うので出力が変わる
#   safe_json.py       … 材料の読み取り
#   target_display.py … ランキングの狙い目の線の読み方（2026-10-25〜）
#   index.html         … データの印を埋めるページ（guide- と同じ・2026-10-25〜）
#   guide-*            … 手で書き換えたのを捕まえる
#
#   machine-details/   … ★2026-11-09〜読む★（新台を入れるかを記事の指紋で決める＝auto_rank）
_HUB_SRC = ("assets/data/machines.json", "scripts/hub_prose.json",
            "scripts/build_hub_pages.py", "scripts/page_decision.py",
            "scripts/safe_json.py", "scripts/target_display.py", "guide-",
            "index.html",
            # ★ランキング上位10の恩恵の一言★（2026-11-07）＝一言の置き場と、その形を決める道具
            "assets/data/ranking-notes.json", "scripts/ranking_note.py",
            # ★ホールにほとんど無い機種をランキングから外す控えと道具★（2026-11-09）
            "assets/data/hall-presence.json", "scripts/hall_presence.py",
            # ★新台をランキングに入れる判定（記事データと指紋）★（2026-11-09・Codex）＝
            #   記事に狙い目が出ているかで新台が入る・外れるので、記事データと判定の道具も引き金
            "assets/data/machine-details/", "scripts/target_projection.py",
            # ★リセット時お得な順の並び順と、それを作る道具★（2026-11-09）
            "assets/data/reset-ev-order.json", "scripts/reset_ev.py")


def _touches(paths, srcs) -> bool:
    """★引き金を引く変更か★（判定はここ1か所）

    ★2か所に書かない★（2026-09-11）＝早見表用と狙い目用に同じ
    書き方を並べたら、★壊し方の目印が2件になって機械が断った★。
    同じ規則が2つあると、片方だけ直して食い違う。
    """
    for p in paths:
        p = str(p or "").replace("\\", "/")
        for w in srcs:
            if p == w or p.startswith(w):
                return True
    return False


def touches_hub(paths) -> bool:
    """★早見表が古くなり得る変更か★（2026-09-01）

    ★実際に起きたこと★＝並べ替えたのに `--legacy` を流さず、
    早見表が古いまま残り、CIが3回続けて赤くなった。
    ★手元では何も止まらなかった★ので、ここで見る。
    """
    return _touches(paths, _HUB_SRC)


# ★★狙い目の文が手書きへ戻っていないか★★（2026-09-11）
#   狙い目は、チェッカーの値から `target_display.py` が作る。
#   ★手書きに戻されると、また一覧・機種ページ・カウンターが分かれる★
#   （2026-09-11の実測＝交換率を持つ51機種すべてで食い違っていた）。
#
#   machines.json            … 材料（checker）と生成物（strategy）の置き場
#   machine-details/         … 狙い目の箱の置き場
#   target_display.py        … 作る側そのもの
#   safe_json.py             … 材料の読み取り
#   machine.html … ★描く側★（予備生成器・所有権の印の読み方がここにある）
_TD_SRC = ("assets/data/machines.json", "assets/data/machine-details",
           "scripts/target_display.py", "scripts/safe_json.py",
           "machine.html")


# ★★機種ページ（machines/<slug>/index.html）が古くなり得る変更★★（2026-11-10・洗い出し4回目）＝
#   ページを作るコード（説明文など）を直しても、データが変わらない機種のページは作り直されず、
#   検索結果・SNSカードの文だけ古いまま残った（新台29機種）。作る側とデータの両方を引き金にする。
_PAGES_SRC = ("machine.html", "setting.html", "scripts/build_machine_pages.py", "scripts/publish_new_machine.py",
              "scripts/page_decision.py", "scripts/target_display.py", "scripts/target_projection.py",
              "scripts/updated_dates.py", "scripts/gates.py", "scripts/build_new_article.py",
              "assets/data/machines.json", "assets/data/machine-details/", "assets/data/pochipochi.json")


def touches_pages(paths) -> bool:
    return _touches(paths, _PAGES_SRC)


def pages_check_problem(changed, run) -> str:
    """★機種ページの点検が要るなら流して、駄目なら理由を返す★（早見表の点検と同じ形）"""
    if not touches_pages(changed):
        return ""
    code, out = run(["build_machine_pages.py", "--check-pages"])
    for line in str(out or "").strip().splitlines():
        print("   " + line)
    return "機種ページが古いまま" if code != 0 else ""


def touches_target(paths) -> bool:
    """★狙い目の文が手書きへ戻り得る変更か★（2026-09-11）"""
    return _touches(paths, _TD_SRC)


def target_check_problem(changed, run) -> str:
    """★狙い目の文の点検が要るなら流して、駄目なら理由を返す★

    run(引数の並び) -> (終了コード, 出力)  … 試験では差し替える
    """
    if not touches_target(changed):
        return ""
    code, out = run(["target_display.py", "--check"])
    for line in str(out or "").strip().splitlines():
        print("   " + line)
    return "狙い目の文が手書きと食い違っている" if code != 0 else ""


# ★★カウンターの注記が、判定と噛み合わなくなっていないか★★（2026-09-12）
#   注記は読者の画面（カウンターのすぐ下）に出る。
#   ★直す前に実測したこと★＝画面に出る注記703本のうち、
#   ・選べない交換率（等価・現金）で着席の基準を書いていたもの
#   ・カウンター自身が「候補」と判定する値を「狙い目・基準」と書いていたもの
#   が合わせて76本あった（バベルは判定900Gに対し注記が730G＝160G早い）。
#
#   machines.json  … 注記そのものと、判定の境目（候補・狙い目・強め）の置き場
#   note_text.py   … 直す側・見る側
#   machine.html   … ★どの注記が画面に出るかを決める側★
#                    （行→交換率の重ね方がここにある。変わると件数が狂う）
_NOTE_SRC = ("assets/data/machines.json", "scripts/note_text.py",
             "scripts/target_display.py", "machine.html")


def touches_note(paths) -> bool:
    """★注記が判定と食い違い得る変更か★（2026-09-12）"""
    return _touches(paths, _NOTE_SRC)


def note_check_problem(changed, run) -> str:
    """★注記の点検が要るなら流して、駄目なら理由を返す★"""
    if not touches_note(changed):
        return ""
    code, out = run(["note_text.py", "--check"])
    for line in str(out or "").strip().splitlines():
        print("   " + line)
    return "カウンターの注記が判定と噛み合っていない" if code != 0 else ""


def workflow_python_versions(read=None) -> dict:
    """★2つのワークフローが宣言しているPythonの版★（2026-09-03）

    ★違うとUnicodeの表が違う★＝事前CIが緑でも本番だけ落ちる入力があり得る
    （`audit_site.py` の字形判定に効く。Codexの6回目の指摘3）。
    ★このプロジェクトが3回やられている型★（手元とCIで条件が違う）。
    """
    if read is None:
        def read(rel):
            with open(os.path.join(BASE, rel), encoding="utf-8") as f:
                return f.read()
    out = {}
    for rel in (".github/workflows/pages-rehearsal.yml",
                ".github/workflows/publish-pages.yml"):
        try:
            txt = read(rel)
        except Exception:                     # noqa: BLE001
            out[rel] = None                   # ★読めないときは「分からない」★
            continue
        # ★★コメントを読み違えない★★（2026-09-03・Codexの8回目の指摘4）
        #   ★最初の一致しか見ていなかった★ので、
        #   `# 旧確認用 python-version: "3.13.5"` のような行があると
        #   **実際の設定ではなくコメントを読む**＝防ぎたいずれが緑になる。
        #   ★コメントを落としてから探し、ちょうど1件でなければ「分からない」★
        _lines = []
        for _ln in txt.split("\n"):
            _i = _ln.find("#")
            _lines.append(_ln if _i < 0 else _ln[:_i])
        hits = re.findall(r'python-version:\s*"([^"]+)"', "\n".join(_lines))
        # ★1件でなければ「分からない」に倒す★（fail-closed）＝
        #   ジョブが増えて設定が2つになったら、人が見て決める。
        out[rel] = hits[0] if len(hits) == 1 else None
    return out


def python_version_problem(vers: dict) -> str:
    """★版がそろっているか★（そろっていなければ理由を返す）。

    ★読めない・書いていないときも止める★（fail-closed）＝
    「分からない」を「大丈夫」にしない。
    """
    vals = list(vers.values())
    if any(v is None for v in vals):
        miss = [k for k, v in vers.items() if v is None]
        return f"ワークフローのPythonの版を読めません: {miss}"
    if len(set(vals)) != 1:
        return ("★CIと本番でPythonの版が違います★: "
                + " / ".join(f"{k.split('/')[-1]}={v}" for k, v in vers.items())
                + "（Unicodeの表が違うと、事前CIが緑でも本番だけ落ちます）")
    return ""


def hub_check_problem(changed, run) -> str:
    """★早見表の点検が要るなら流して、駄目なら理由を返す★（2026-09-01）

    run(引数の並び) -> (終了コード, 出力)  … 試験では差し替える

    ★切り出した理由★（Codexの指摘2）＝
      直す前は引き金（`touches_hub`）の試験しか無かったので、
      ★関所の本体から呼び出しを丸ごと外しても、試験は緑のまま★だった。
      いまは `selftest` が「本体がこれを呼んでいるか」も見る。
    """
    if not touches_hub(changed):
        return ""
    code, out = run(["build_hub_pages.py", "--check"])
    for line in str(out or "").strip().splitlines():
        print("   " + line)
    return "早見表が古いまま" if code != 0 else ""


def _check_hub_wiring() -> list:
    """★早見表の配線★（中身は共通の関数に寄せてある）"""
    return _check_gate_wiring("build_hub_pages.py", "早見表")


def _check_target_wiring() -> list:
    """★狙い目の文の配線★"""
    return _check_gate_wiring("target_display.py", "狙い目の文")


def _check_note_wiring() -> list:
    """★注記の点検の配線★"""
    return _check_gate_wiring("note_text.py", "カウンターの注記")


def _check_gate_wiring(fail_script: str, name: str) -> list:
    """★早見表の点検が「本当に呼ばれ、失敗が関所へ伝わる」か★

    （2026-09-01・Codexのレビュー31の指摘1）
    ★構文木で順序を見るだけでは足りない★＝
      `if False:` で囲む／入れ子の関数に囮を置く／結果を `ng` に入れない、
      はどれも順序の検査では捕まらない。
    ★本物の `main()` を1回通す★＝外に出る所（git・別プロセス）は
      全部差し替えるので、実の git には触らない。
    """
    import contextlib as _cl
    import io as _io

    calls = []

    class _R:
        def __init__(self, code, out):
            self.returncode = code
            self.stdout = out
            self.stderr = ""

    def fake_run(cmd, *a, **k):
        joined = " ".join(str(x) for x in list(cmd))
        calls.append(joined)
        # ★★落とすのは「調べている1つ」だけ★★（罠④）＝
        #   両方を落とすと、片方の配線を外しても、もう片方が赤くして
        #   「通っている」ように見える。
        if fail_script in joined and "--check" in joined:
            return _R(1, "★古いままです★（試験の偽物）")
        return _R(0, "")

    g = globals()
    fakes = {
        "_warn_unreported": lambda: None,
        "_verified_range": lambda: [],
        # ★作る側だけを変えた push★＝記事データは1件も変わっていない
        #   ★2つの関所の引き金を両方立てる★＝どちらも呼ばれることを見る。
        "_changed_paths": lambda: ["scripts/build_hub_pages.py",
                                   "scripts/target_display.py"],
        "git_unknown": lambda: [],
        "push_ranges": lambda *_a, **_k: [],
    }
    real = {n: g[n] for n in fakes}
    real_run = subprocess.run
    keep_argv = sys.argv
    # ★★標準入力も差し替える★★（2026-09-02・実際に固まった）
    #   `main()` は
    #     push_ranges("" if sys.stdin.isatty() else sys.stdin.read())
    #   と書いてあり、★`push_ranges` を差し替えても
    #   `sys.stdin.read()` は先に評価される★。
    #   親から開いたままのパイプを受け継ぐと**永久に待つ**。
    #   ★CIの一覧にこの自己試験があるので、CIを固めるところだった★。
    _keep_stdin = sys.stdin
    for n, f in fakes.items():
        g[n] = f
    subprocess.run = fake_run
    sys.argv = ["pre_push_check.py"]
    sys.stdin = _io.StringIO("")
    try:
        buf = _io.StringIO()
        with _cl.redirect_stdout(buf):
            code = main()
    except Exception as e:                                   # noqa: BLE001
        return [f"関所の本体が例外で終わりました（{type(e).__name__}: {e}）"]
    finally:
        for n in real:
            g[n] = real[n]
        subprocess.run = real_run
        sys.argv = keep_argv
        sys.stdin = _keep_stdin

    bad = []
    if not any(fail_script in c and "--check" in c for c in calls):
        bad.append(f"{name}の点検が呼ばれていません"
                   "（作る側だけを変えた push で届いていない）")
    if code != 1:
        bad.append(f"{name}の点検が赤なのに push を止めません（返り {code}）")
    if not any("audit_site.py" in c and "--skill-audit" in c for c in calls):
        bad.append("手順書の監査が呼ばれていません")
    return bad


def _lock_is_live() -> bool:
    """★いま無人タスクが動いているか★（task_guard.lock_is_live の1か所）

    ★「今日動いたか」ではない★＝更新タスクは毎朝動くので、
    その数え方だと**毎日ずっと効いて**しまい、対話セッションが
    壊し方を1行消すだけで押し出しが止まった（2026-09-21・自分で踏んだ）。
    ★これは認可ではない★＝同じ権限ならロックは作れる。
    止めているのは「うっかり消すこと」であって、悪意ではない
    （manual-commit が記録であって認可でないのと同じ）。
    """
    import task_guard as _tg
    return bool(_tg.lock_is_live())


def append_only_problem(changed, diff_of=None, unattended=False) -> str:
    """★無人の日は、壊し方の仕組みへ「足す」ことしかできない★ → 問題の文

    ★なぜ要るか（2026-09-21・運営者の判断）★＝自己修正の条件が
    ③「壊し方を登録しろ」と⑤「壊して確かめる仕組みに触るな」で食い違い、
    ★無人タスクは自己修正を原理的に完了できなかった★（実例＝#635）。
    運営者の判断＝**足すだけなら許す**。

    ★ここで守るのは `mutation_check.py` だけ★（2026-09-21・実測して決めた）＝
    ほかの見張り（承認の記録など）まで禁止にすると、
    ★毎朝の記事直しが全部止まる★（無人タスクは記事を直すたびに
    `template-approval.json` を書き換えている＝正規の動き）。
    ★関所を足す前に、いま通っている通行人を数える★の実行。

    ★消えた行が1行でもあれば止める★＝並べ替え・書き直しも「足す」ではない。
    ★対話セッションは見ない★（自己修正の条件は無人タスクの話）＝
    人が守りを動かしたら、その壊し方も動かすしかない。
    ★見分けるのは「いま無人が動いているか」★（_lock_is_live）。
    """
    if not unattended:
        return ""
    target = "scripts/mutation_check.py"
    if target not in set(changed or []):
        return ""
    diff = (diff_of or (lambda p: _git("diff", "--unified=0",
                                       "@{u}...HEAD", "--", p)))(target)
    if diff is None:
        return (f"{target} の差分を読めません"
                "（無人の日は『足すだけ』かを確かめられません）")
    gone = [x for x in str(diff).splitlines()
            if x.startswith("-") and not x.startswith("---")]
    if not gone:
        return ""
    return (f"★無人の日に {target} から {len(gone)} 行が消えています★"
            "／自己修正で触ってよいのは**足すことだけ**です"
            "（既存の壊し方の書き換え・削除は禁止）"
            f"／消えた行の例: {gone[0][:70]}")


def _check_ci_like_wiring() -> list:
    """★GitHubと同じ条件の試験が「本当に呼ばれ、失敗が関所へ伝わる」か★

    （2026-09-20・この守りを足したその日に、押し出しの関所が自分で
      「この守りを見ている試験がありません」と止めた＝狙いどおり）
    ★関数だけの試験では足りない★＝`ng` へ入れる行を消しても緑のまま（罠③）。
    ★本物の `main()` を1回通す★＝外に出る所は全部差し替える。
    ★落とすのは調べている1つだけ★（罠④）＝ほかは全部通す。
    """
    import contextlib as _cl
    import io as _io

    seen = []

    class _R:
        def __init__(self, code, out):
            self.returncode, self.stdout, self.stderr = code, out, ""

    g = globals()
    fakes = {
        "_warn_unreported": lambda: None,
        "_verified_range": lambda: [],
        "_changed_paths": lambda: ["scripts/adoption_basis.py"],
        "git_unknown": lambda: [],
        "push_ranges": lambda *_a, **_k: [],
        "_ci_like_problems": lambda touched, run=None: (
            seen.append(list(touched or [])) or ["★NG 偽物（試験）"]),
    }
    real = {n: g[n] for n in fakes}
    real_run = subprocess.run
    keep_argv, keep_stdin = sys.argv, sys.stdin
    for n, f in fakes.items():
        g[n] = f
    subprocess.run = lambda cmd, *a, **k: _R(0, "")
    sys.argv = ["pre_push_check.py"]
    sys.stdin = _io.StringIO("")
    try:
        buf = _io.StringIO()
        with _cl.redirect_stdout(buf):
            code = main()
        out = buf.getvalue()
    except Exception as e:                                   # noqa: BLE001
        return [f"関所の本体が例外で終わりました（{type(e).__name__}: {e}）"]
    finally:
        for n in real:
            g[n] = real[n]
        subprocess.run = real_run
        sys.argv, sys.stdin = keep_argv, keep_stdin

    bad = []
    if not seen:
        bad.append("GitHubと同じ条件の試験が呼ばれていません"
                   "（スクリプトを変えた push で届いていない）")
    elif "scripts/adoption_basis.py" not in seen[0]:
        bad.append("触ったスクリプトが渡されていません")
    if code != 1:
        bad.append("GitHubと同じ条件の試験が赤なのに push を止めません"
                   f"（返り {code}）")
    if "偽物（試験）" not in out:
        bad.append("落ちた理由が画面に出ていません")
    return bad


def _ci_like_problems(touched, run=None) -> list:
    """★GitHubと同じ条件でも、触ったスクリプトの試験が通るか★

    ★GitHubと手元の違いは「控えがあるかどうか」★＝
    確定値・台帳・ログはリポジトリの外にあり、GitHubの機械には無い。
    GitHubは**空の控えを作ってから**試験を流すので、ここでも同じ形にする。
    ★空の置き場をそのまま使うと「控えが無い」で全部落ちる★ので、
    `confirmed_values --init` を必ず先に通す（＝GitHubと同じ手順）。

    ★試験を持たないスクリプトは飛ばす★（`--selftest` が無いものは
    そもそもGitHubでも動かない）。
    """
    out = []
    items = [p for p in (touched or [])
             if p.startswith("scripts/") and p.endswith(".py")]
    if not items:
        return out
    run = run or (lambda args, env: subprocess.run(
        args, cwd=BASE, capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env))
    docs = tempfile.mkdtemp(prefix="ci_like_docs_")
    env = dict(os.environ, UCHIDOKORO_DOCS=docs, PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1")
    run([sys.executable, os.path.join(BASE, "scripts", "confirmed_values.py"),
         "--init"], env)
    for p in items:
        full = os.path.join(BASE, p)
        try:
            with open(full, encoding="utf-8", errors="replace") as fh:
                if "--selftest" not in fh.read():
                    continue
        except OSError:
            continue                      # 消したファイルは見ない
        r = run([sys.executable, full, "--selftest"], env)
        if r.returncode != 0:
            tail = [x for x in (r.stdout or "").splitlines()
                    if x.startswith("❌") or "想定外" in x][:2]
            out.append("★NG " + p + " がGitHubと同じ条件（控えが空）で"
                       "落ちます: " + (" ／ ".join(tail)[:160] or "理由不明"))
    if out:
        out.append("→ 試験が★リポジトリの外の控え★を読んでいないか"
                   "確かめてください（本物の登録関数を通して、"
                   "一時の置き場へ自分で材料を作る）")
    return out


def hub_check_reachable() -> str:
    """★早見表の点検が、記事用の早期returnより前にあるか★（2026-09-01）

    ★文字が在るかだけでは足りない★（Codexのレビュー30の指摘1）＝
      呼び出しが早期returnの後ろにあると、`build_hub_pages.py` だけを
      変えた push では**一度も到達しない**（実際にそうなっていた）。
    ★構文木で位置を比べる★＝並べ替えたら赤くなる。
    """
    import ast as _ast
    import inspect as _insp
    try:
        src = _insp.getsource(main)
        tree = _ast.parse(src)
    except Exception as e:                                   # noqa: BLE001
        return f"関所の本体を読めません（{type(e).__name__}）"

    call_line = None
    for node in _ast.walk(tree):
        if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Name) \
                and node.func.id == "hub_check_problem":
            call_line = (node.lineno if call_line is None
                         else min(call_line, node.lineno))
    if call_line is None:
        return "関所の本体が早見表の点検を呼んでいません"

    ret_line = None
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.If):
            continue
        cond = _ast.get_source_segment(src, node.test) or ""
        if "not a.always" in cond and "not hit" in cond:
            ret_line = (node.lineno if ret_line is None
                        else min(ret_line, node.lineno))
    if ret_line is None:
        return ("記事データの早期returnが見つかりません"
                "（この検査の前提が変わっています）")
    if call_line > ret_line:
        return ("★早見表の点検が、記事データの早期returnより後ろにあります★"
                f"（点検 {call_line}行目 ／ 早期return {ret_line}行目）"
                "＝作る側だけを変えた push で一度も流れません")
    return ""


def touches_articles(paths) -> bool:
    """★読者に出る記事を書き換えているか★（照合を求める範囲）

    ★この関所（verify-commit）が守っているのは記事の書き換え★なので、
    スクリプトだけの変更には照合を求めない。
    """
    for p in paths:
        p = str(p or "").replace("\\", "/")
        if p.startswith("assets/data/machine-details/") \
                or p == "assets/data/machines.json" \
                or p.startswith("machines/"):
            return True
    return False


# ★新台の公開でも必ず変わる共通のファイル★（レーンの判定から外す）
_SHARED = ("assets/data/machines.json", "sitemap.xml")


def new_machine_lane(paths, lane_slugs) -> bool:
    """★その日の新台レーンだけを触ったコミットか★（2026-08-28）

    ★照合（verify-commit）は修理レーンのための関所★で、
    新台には別の関所（`prepush_gate` と公開経路の検査）がある。
    ★新台レーンのコミットまで止めると、押し出せなくなる★
    （新台タスクが遅れた日や手で回した日に必ず起きる）。
    """
    slugs = set(lane_slugs or ())
    if not slugs:
        return False
    saw = False
    for p in paths:
        p = str(p or "").replace("\\", "/")
        if p in _SHARED or p.startswith("guide-"):
            continue
        if p.startswith("assets/data/machine-details/"):
            s = p.split("/")[-1][:-5] if p.endswith(".json") else ""
            if s in slugs:
                saw = True
                continue
            return False
        if p.startswith("machines/"):
            s = p.split("/")[1] if "/" in p[9:] + "/" else ""
            if s in slugs:
                saw = True
                continue
            return False
        if touches_articles([p]):
            return False
    return saw


_ORDER_FILE = "assets/data/machines.json"


def order_only(before_text, after_text) -> bool:
    """★機種一覧の変更が「並べ替えだけ」か★（2026-09-25）

    ★なぜ要るか★＝更新タスクは毎朝、担当を取る前に並べ替えをする
    （手順書 STEP 0-W）。ところが夜の新台タスクが0時を過ぎてから公開すると、
    その日は既に「無人が動いた日」になり、★機種一覧を触ったコミットは
    全部、1機種ぶんの照合を求められる★。並べ替えはどの機種のものでもない
    ので照合を通す道が無く、★2026-09-24の朝は押し出せずに取り消した★。

    ★照合が守っているのは「記事の書き換え」★。並べ替えは中身を1文字も
    変えないので、★中身がまったく同じで順番だけが違う★ことを機械が
    確かめられれば、照合は要らない。

    ★厳しく読む★＝同じキーの重複・NaN は読めないものとして扱う
    （後勝ちで中身を差し替えられるため）。読めなければ False（照合を求める）。
    ★比べ方は「重なりも数える」★（件数が同じでも、1件を2つに増やして
    別の1件を消す形を通さない）。
    """
    import safe_json as _sj

    def _load(text):
        return json.loads(text, object_pairs_hook=_sj._no_duplicate_keys,
                          parse_constant=_sj._reject_constant)
    try:
        a, b = _load(before_text), _load(after_text)
    except Exception:                                        # noqa: BLE001
        return False
    if not (isinstance(a, list) and isinstance(b, list)):
        return False

    def _key(x):
        return json.dumps(x, ensure_ascii=False, sort_keys=True)
    return sorted(map(_key, a)) == sorted(map(_key, b))


def order_only_commit(sha, paths, git=None) -> bool:
    """★そのコミットが記事に触れているのは「機種一覧の並べ替え」だけか★
    （2026-09-25）

    ★見る順★＝①記事に触れるファイルが機種一覧1本だけ
    ②親がちょうど1つ（合流や最初のコミットは見ない＝照合を求める）
    ③親とそのコミットの機種一覧が `order_only`。
    ★早見表・キャッシュの版・承認の記録は、もともと照合の対象ではない★
    （`touches_articles` が見ていない）。早見表が機種一覧と合っているかは、
    この関所のあとの `build_hub_pages.py --check` が見る。
    ★git に聞けなければ False★（照合を求める側に倒す）。
    """
    git = git or _git
    arts = sorted({str(p or "").replace("\\", "/") for p in paths
                   if touches_articles([p])})
    if arts != [_ORDER_FILE] or not sha:
        return False
    par = (git("rev-list", "--parents", "-n", "1", sha) or "").split()
    if len(par) != 2:
        return False
    before = git("show", f"{par[1]}:{_ORDER_FILE}")
    after = git("show", f"{sha}:{_ORDER_FILE}")
    if before is None or after is None:
        return False
    return order_only(before, after)


def needs_check(sha, paths, lane, git=None) -> bool:
    """★そのコミットに照合を求めるか★（★判断はここの1か所★）

    ①記事に触れていない → 求めない
    ②その日の新台レーンだけ → 求めない（新台には別の関所がある）
    ③機種一覧の並べ替えだけ → 求めない（2026-09-25）
    それ以外は求める。
    """
    if not touches_articles(paths):
        return False
    if new_machine_lane(paths, lane):
        return False
    if order_only_commit(sha, paths, git=git):
        return False
    return True


def gate_active(data: dict, today: str) -> tuple:
    """★今日、照合を求めるか★ → (求めるか, 照合済みコミットの集合)

    ★切り出した理由★＝対照実験が空振りだった（罠④）。
      `_verified_range()` は、この判断のあとに
      ★記事を触った未pushのコミットが実際にあるか★も見るので、
      手元にそれが無い日は**どの場合も「通す」**になり、
      狙った判断を一度も通らずに緑になっていた。

    ★★その日に一度でも無人がいたか★★（2026-08-30・Codexの指摘1）
      ★タスクごとの `unattended` を見てはいけない★＝
      あれは担当のたびに上書きされるので、
      ★無人 → 手動の順に動かすと、無人だった記録が消える★
      （自分で再現した：無人が作った未照合コミットまで通った）。
      `day.had_unattended` は**増える方向にしか動かない**。
    ★目印が無い古い記録は「無人だった」とみなす★（fail-closed）
    """
    verified, active = set(), False
    # ★★手作業の記録は日をまたいでも生きる★★（2026-08-31・台帳#527）
    #   `--no-verify` の置き換え。由来だけを人の記録で埋め、
    #   他の検査は全部通す（Codexの4回目の指摘）。
    for r in (data.get("manual_commits") or []):
        if isinstance(r, dict) and r.get("commit"):
            verified.add(str(r["commit"]))
    _day = (data.get("day") or {})
    same_day = str(_day.get("date") or "") == today
    if same_day:
        for c in (_day.get("verified_commits") or []):
            verified.add(str(c))
    had = _day.get("had_unattended") if same_day else None
    for _name, e in (data.get("tasks") or {}).items():
        if not isinstance(e, dict) or e.get("run_date") != today:
            continue
        if not e.get("guard_slug"):
            continue
        if had is None:
            active = True
        if e.get("verified_commit"):
            verified.add(str(e["verified_commit"]))
    if had is True:
        active = True
    return active, verified


def _verified_range() -> list:
    """★無人タスクが直したコミットが、照合を通っているか★（2026-08-21・Codex依頼249）

    ★なぜ要るのか★
      `task_guard verify-commit`（関所が見た内容と実際のコミットの突き合わせ）を
      作ったが、**push の側が見ていなかった**。
      ・verify-commit を省いても push できた
      ・先に未pushのコミットが積まれていると、最新1件だけ照合しても
        それ以前が一緒に push された

    ★★実際の範囲★★（2026-08-30に言い直した）
      ここは「無人タスクが作ったコミットか」を見分けていない。
      ★その日に**無人で動いた**担当があれば、
        記事を書き換えた未pushのコミットは全部★照合を求める
      （対話セッションの手作業も含む）。

    ★★手で動かした担当は数えない★★（2026-08-30・運営者の指摘
      「手動実行は例外としないとテストできないじゃん」）
      ★直す前は無人か手動かを見ていなかった★ので、
      タスクを手で試した日は、対話セッションが記事データを触った
      コミットを**一切 push できなかった**
      ＝★タスクを手で試すと、その日は仕事が出せない＝テストできない★。
      無人かどうかは `claim` のときに `task.lock` が生きていたかで記録する
      （`task_guard.lock_is_live` / `unattended`）。
      ★目印が無い古い記録は「無人だった」とみなす★（fail-closed）。

    戻り値: 止めるべき理由の一覧（空なら通してよい）
    """
    state = _lp.doc("task_guard.json")
    if not os.path.exists(state):
        return []                          # 記録が無い＝無人タスクは動いていない
    try:
        with open(state, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as e:                 # noqa: BLE001
        # ★★読めない・壊れているときは止める★★（2026-08-30・Codexの指摘4）
        #   直す前は「記録が無い」と同じ扱いで**素通し**だった。
        #   ＝ロックの判定をどれだけ厳しくしても、
        #     ★最後の関所が状態を読めないだけで全部通ってしまう★。
        return [f"担当の記録が読めません（{type(e).__name__}）: "
                "壊れていないか確かめてください"]
    # ★対象はその日の無人タスクだけ★（2026-08-21）
    #   全期間の記録を見ると、対話セッションが手で作ったコミットまで
    #   「照合していない」と止めてしまい、鉄則4（当日中にpush）が守れない。
    today = datetime.now().strftime("%Y-%m-%d")
    # ★★その日ぶんの照合済みは、機種を替えても消えない★★
    #   （2026-08-21・Codexの指摘3）
    #   タスクごとの verified_commit は機種を替えると捨てられるので、
    #   ★3機種ぶんをためて最後にまとめて push すると、
    #     1・2機種目が「照合していない」ことになって止まった★。
    active, verified = gate_active(data, today)
    if not active:
        return []                  # 今日は無人タスクが機種を触っていない
    # ★いま push しようとしているコミット★（決めるのは push_commits だけ）
    #   ★直す前はここだけ `origin/main..HEAD` 決め打ちだった★
    #   （2026-08-28・Codexの12回目）＝別の枝・タグで外せた。
    _d = (data.get("day") or {})
    lane = list((_d.get("unlimited_slugs") or [])
                if str(_d.get("date") or "") == today else [])
    out = []
    for sha, subject in push_commits():
        if sha in verified:
            continue
        # ★★記事に触っていないコミットには照合を求めない★★（2026-08-28）
        #   ★直す前は「今日タスクが動いていたら未pushの全部」だった★ので、
        #   対話セッションが作ったスクリプトの直しまで push できなくなった
        #   （実際に、夜の新台タスクを直すコミットが止められた）。
        #   照合は**記事の書き換え**を守る仕組みで、
        #   無人タスクの記事コミットは必ず記事データに触るので守りは弱まらない。
        _paths = commit_paths(sha)
        if _paths is not None:
            # ★判断は needs_check の1か所★（記事に触れない／新台レーン〈2026-08-28〉
            #   ／機種一覧の並べ替えだけ〈2026-09-25〉）
            if not needs_check(sha, _paths, lane):
                continue
        out.append(f"{sha[:12]} {subject[:60]}")
    return out


def commit_paths(sha, cwd=None):
    """★そのコミットが触ったファイル★（読めなければ None＝照合を求める側）

    ★★名前の変更は「消した元」と「足した先」の両方を出す★★
    （2026-09-25・Codexの指摘・実物で確かめた）＝`--no-renames`。
    ★直す前は付けていなかった★ので、git が名前の変更と判定すると
    ★変更後の名前しか出なかった★（実物＝024184f3 は
    `legacy/hokuto_checker.html` だけ）。記事（`machines/<slug>/`）を
    見張りの外へ動かして中身も書き換え、機種一覧の並べ替えと一緒に
    コミットすると、並べ替えだけに見えて★照合なしで通った★。
    """
    f = subprocess.run(["git", "-C", cwd or BASE, "show", "--no-renames",
                        "--name-only", "--format=", sha], capture_output=True)
    if f.returncode != 0:
        return None
    return [x.strip() for x in f.stdout.decode("utf-8", "replace").splitlines()
            if x.strip()]


_TODAY = datetime.now().strftime("%Y-%m-%d")


def _selftest() -> int:
    """★自分の出力が utf-8 で書けること★（2026-08-28・実際に push が全部止まった）

    ★この関所は git のフックから呼ばれる★ので、出力先が
    Windows の既定（cp932）になる。検査は全部通っているのに、
    結果の行に含まれる ✅ を書こうとして落ち、
    ★終了コードが 1 になって push が拒否された★。
    （読む側には「関所が止めた」ようにしか見えない）
    """
    ok = []

    def t(name, cond):
        print(("✅ " if cond else "❌ ") + name)
        ok.append(bool(cond))

    # ★★本番と同じ形で確かめる★★（2026-08-28・罠④）
    #   ★いまの設定を見るだけでは足りない★＝試験は
    #   `PYTHONIOENCODING=utf-8` で走ることが多いので、
    #   ★固定していなくても utf-8 になり、守りを外しても緑のまま★だった。
    #   関所は git のフックから **cp932 の設定で** 呼ばれるので、
    #   自分を その設定で呼び直して、合格の記号が書けるかを見る。
    _env = {**os.environ, "PYTHONIOENCODING": "cp932"}
    _env.pop("PYTHONUTF8", None)
    r = subprocess.run([sys.executable, os.path.abspath(__file__),
                        "--echo-check"],
                       capture_output=True, env=_env, cwd=BASE)
    t("★★Windowsの既定（cp932）で呼ばれても、合格の記号を書ける★★"
      "／★固定しないと、合格と表示しようとして失敗し、"
      "『検査は通ったのに push できない』になる★",
      r.returncode == 0)
    if r.returncode != 0:
        print("   " + (r.stderr or b"").decode("utf-8", "replace")
              .strip().splitlines()[-1][:120])
    # ★★今回 push するものを、git から受け取って読む★★
    #   （2026-08-28・Codexの10回目の指摘3）
    #   ★決め打ちの `origin/main..HEAD` では、別の枝・タグを送ると
    #     検査の対象から外せた／`origin/main` が無い環境では
    #     複数コミットのうち最後の1件しか見なかった★
    Z = "0" * 40
    t("★★送る範囲を、渡された参照から作る★★",
      push_ranges(f"refs/heads/main aaa refs/heads/main {Z[:39]}1")
      == [f"{Z[:39]}1..aaa"])
    t("★★新しい枝は、そのコミットまで全部を見る★★"
      "／★『向こうに無い』を範囲の始まりにすると git が読めない★",
      push_ranges(f"refs/heads/x bbb refs/heads/x {Z}") == ["bbb"])
    t("　枝を消すときは、送る中身が無いので何も見ない",
      push_ranges(f"(delete) {Z} refs/heads/x ccc") == [])
    t("★★2つの参照を同時に送っても、両方を見る★★",
      len(push_ranges(f"refs/heads/a aaa refs/heads/a {Z[:39]}1\n"
                      f"refs/heads/b bbb refs/heads/b {Z[:39]}2")) == 2)
    t("　渡されなければ空（手で動かしたときは今までの見方に戻る）",
      push_ranges("") == [] and push_ranges("こわれた行") == [])

    # ★★新台レーンのコミットは、修理レーンの照合を求めない★★
    #   （2026-08-28・手動実行で実際に踏んだ＝新台の記事が push できなかった）
    _np = ["assets/data/machine-details/dmm_5090.json",
           "machines/dmm_5090/index.html",
           "assets/data/machines.json", "guide-ichiran.html"]
    t("★★新台だけを触ったコミットは、照合を求めない★★"
      "／★求めていたので、新台タスクが遅れた日は公開できなかった★",
      new_machine_lane(_np, ["dmm_5090"]) is True)
    t("★★新台以外の記事が混ざっていたら、今までどおり照合を求める★★",
      new_machine_lane(_np + ["assets/data/machine-details/hanabi.json"],
                       ["dmm_5090"]) is False)
    t("　その日の新台レーンが空なら、何も免除しない",
      new_machine_lane(_np, []) is False)
    t("　共通のファイルだけなら、新台とは言えない",
      new_machine_lane(["assets/data/machines.json"], ["dmm_5090"]) is False)

    # ★★機種一覧の並べ替えだけのコミットは、照合を求めない★★（2026-09-25）
    #   ★直す前は求めていた★ので、夜の公開が0時をまたいだ日の朝は
    #   並べ替えを押し出せなかった（2026-09-24に実際に取り消した）。
    _OA = json.dumps([{"slug": "a", "name": "甲"}, {"slug": "b", "name": "乙"}],
                     ensure_ascii=False)
    _OB = json.dumps([{"name": "乙", "slug": "b"}, {"slug": "a", "name": "甲"}],
                     ensure_ascii=False)
    t("★★中身が同じで順番だけ違えば「並べ替えだけ」★★",
      order_only(_OA, _OB) is True)
    t("★★1か所でも値が違えば、並べ替えではない★★",
      order_only(_OA, _OB.replace("乙", "丙")) is False)
    t("　件数が違えば、並べ替えではない",
      order_only(_OA, json.dumps([{"slug": "a", "name": "甲"}],
                                 ensure_ascii=False)) is False)
    _Oa, _Ob = {"slug": "a"}, {"slug": "b"}
    t("★★1件を2つに増やして別の1件を消す形は通さない★★（重なりも数える）",
      order_only(json.dumps([_Oa, _Oa, _Ob]), json.dumps([_Oa, _Ob, _Ob]))
      is False)
    t("★★同じキーが2回ある形は読めないものとして扱う★★"
      "（後勝ちで中身を差し替えられる）",
      order_only(_OA, '[{"slug": "b", "name": "x", "name": "乙"},'
                      ' {"slug": "a", "name": "甲"}]') is False)
    t("　一覧の形でなければ、並べ替えとみなさない",
      order_only('{"slug": "a"}', '{"slug": "a"}') is False)
    t("　壊れたJSONは、並べ替えとみなさない", order_only(_OA, "[") is False)

    def _fg(files, parents="c0ffee p4rent"):
        """偽の git（親の一覧と、コミットごとの機種一覧だけを返す）"""
        def _g(*a):
            if a and a[0] == "rev-list":
                return parents + "\n"
            if a and a[0] == "show":
                return files.get(a[1].split(":")[0])
            return None
        return _g
    # ★実物の並べ替えコミット（2026-09-22 5166c434）と同じ4ファイル★
    _reo = ["assets/data/machines.json", "assets/data/template-approval.json",
            "guide-ichiran.html", "service-worker.js"]
    _perm = {"p4rent": _OA, "c0ffee": _OB}
    t("★★並べ替えのコミットは照合を求めない★★"
      "（★求めていたので、2026-09-24の朝は並び順を反映できなかった★）",
      needs_check("c0ffee", _reo, [], git=_fg(_perm)) is False)
    t("★★並べ替えに見せて中身を1つ変えたら、今までどおり照合を求める★★",
      needs_check("c0ffee", _reo, [],
                  git=_fg({"p4rent": _OA, "c0ffee": _OB.replace("乙", "丙")}))
      is True)
    t("★★機種の記事が一緒に入っていたら、並べ替えだけとは言えない★★",
      needs_check("c0ffee", _reo + ["assets/data/machine-details/hanabi.json"],
                  [], git=_fg(_perm)) is True)
    t("　親が2つ（合流）なら見ない＝照合を求める",
      needs_check("c0ffee", _reo, [],
                  git=_fg({**_perm, "p2": _OA}, "c0ffee p4rent p2")) is True)
    t("　git に聞けなければ照合を求める",
      needs_check("c0ffee", _reo, [], git=_fg({})) is True)
    t("　記事に触れないコミットは、今までどおり照合を求めない",
      needs_check("c0ffee", ["scripts/x.py"], [], git=_fg({})) is False)
    t("　新台レーンのコミットは、今までどおり照合を求めない",
      needs_check("c0ffee", _np, ["dmm_5090"], git=_fg({})) is False)
    # ★★push前の照合が、実際にこの判断を通っている★★（罠③）
    #   ★呼び出しを外すと、試験の判断だけが緑のまま並べ替えがまた止まる★。
    #   文字ではなく構文の木で見る（コメントに残った名前を数えない）。
    import ast as _ast
    import inspect as _ins
    _vr_calls = [n for n in _ast.walk(_ast.parse(_ins.getsource(_verified_range)))
                 if isinstance(n, _ast.Call)
                 and getattr(n.func, "id", "") == "needs_check"]
    t("★★push前の照合は needs_check を呼んで決めている★★",
      len(_vr_calls) == 1)
    _vr_paths = [n for n in _ast.walk(_ast.parse(_ins.getsource(_verified_range)))
                 if isinstance(n, _ast.Call)
                 and getattr(n.func, "id", "") == "commit_paths"]
    t("★★push前の照合は、触ったファイルを commit_paths で読んでいる★★"
      "（★名前の変更で元の置き場が消える読み方に戻さない★）",
      len(_vr_paths) == 1)

    # ★★名前を変えたコミットでも、元の置き場が一覧に出る★★
    #   （2026-09-25・Codexの指摘）★本物の git で、名前の変更と判定される
    #   コミットを一時の場所に作って確かめる★（パスを手で渡す試験では、
    #   読み方の穴は見えない）。
    import io as _io
    import shutil as _sh
    _rt = tempfile.mkdtemp(prefix="ppc_rename_")
    try:
        def _rg(*a, text=False):
            r = subprocess.run(
                ["git", "-C", _rt, "-c", "user.name=t", "-c", "user.email=t@t",
                 "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]
                + list(a), capture_output=True, text=text,
                encoding="utf-8" if text else None,
                errors="replace" if text else None)
            return r.stdout if r.returncode == 0 else None

        def _rw(rel, body):
            p = os.path.join(_rt, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with _io.open(p, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(body)
        _rg("init", "-q")
        _art = "".join(f"記事の本文 {i} 行目です。\n" for i in range(60))
        _rw("machines/foo/index.html", _art)
        _rw(_ORDER_FILE, _OA)
        _rg("add", "-A")
        _rg("commit", "-q", "-m", "a")
        # 記事を見張りの外へ動かして少し書き換え、機種一覧は並べ替えるだけ
        os.remove(os.path.join(_rt, "machines", "foo", "index.html"))
        _rw("legacy/foo.html", _art + "書き足した1行です。\n")
        _rw(_ORDER_FILE, _OB)
        _rg("add", "-A")
        _rg("commit", "-q", "-m", "b")
        _rsha = (_rg("rev-parse", "HEAD", text=True) or "").strip()
        _plain = [x for x in (_rg("show", "--name-only", "--format=", _rsha,
                                  text=True) or "").splitlines() if x.strip()]
        t("　（前提）git はこれを名前の変更と見ている（ふつうに読むと元の置き場が出ない）",
          bool(_rsha) and "machines/foo/index.html" not in _plain
          and "legacy/foo.html" in _plain)
        _cp = commit_paths(_rsha, cwd=_rt) if _rsha else None
        t("★★名前を変えたコミットでも、元の置き場（machines/…）が一覧に出る★★",
          _cp is not None and "machines/foo/index.html" in _cp)
        t("★★記事を見張りの外へ動かして並べ替えと混ぜても、照合を求める★★"
          "（★直す前は並べ替えだけに見えて、照合なしで通った★）",
          needs_check(_rsha, _cp or [], [],
                      git=lambda *a: _rg(*a, text=True)) is True)
    finally:
        _sh.rmtree(_rt, ignore_errors=True)

    # ★★gitに聞けなかったら、pushを止める★★（2026-08-28・Codexの13回目）
    #   ★私が今日入れた穴★＝失敗を「対象0件」と読んで、
    #   検査を全部飛ばして push できた（安全と反対側）。
    _keep_failed = list(_GIT_FAILED)
    try:
        _GIT_FAILED.clear()
        t("　（前提）ふつうは聞けている", _git("rev-parse", "HEAD") is not None
          and not git_unknown())
        _GIT_FAILED.clear()
        _bad = _git("log", "--format=%H", "0000000000000000000000000000000000000000..HEAD")
        t("★★聞けなかったことを覚えている★★"
          "／★覚えていないと『変更が無い』と読んで検査を全部飛ばす★",
          _bad is None and len(git_unknown()) == 1)
    finally:
        _GIT_FAILED.clear()
        _GIT_FAILED.extend(_keep_failed)

    # ★★新しい枝は「先端の1コミット」ではない★★
    #   （2026-08-28・Codexの12回目・実測で確かめた）
    #   `git show <指紋>` は先端しか出さないので、
    #   ★枝の途中で記事を変えて、最後に無関係なコミットを置くと外せた★。
    _tip = (_git("rev-parse", "HEAD") or "").strip()
    _prev = (_git("rev-parse", "HEAD~3") or "").strip()
    if _tip and _prev:
        _one = [x for x in
                (_git("show", "--name-only", "--format=", _tip) or "").splitlines()
                if x.strip()]
        _all = [x for x in
                (_git("log", "--format=%H", f"{_prev}..{_tip}") or "").splitlines()
                if x.strip()]
        t("　（前提）直近3コミットぶんの範囲がある", len(_all) == 3)
        t("★★先端だけを見ると、手前のコミットの変更を見落とす★★"
          "／★新しい枝を送るときに、これで検査から外せた★",
          len(_all) > 1 and len(_one) >= 1)

    # ★★早見表が古くなり得る変更か★★（2026-09-01新設）
    #   ★実際に起きたこと★＝並べ替えたのに作り直さず、CIが3回赤くなった。
    #   ★手元では1本も止めていなかった★（実測：build_hub_pages --selftest /
    #   audit_site / crosscheck_gates とも素通り）。
    t("★早見表：並べ替えたら見る★",
      touches_hub(["assets/data/machines.json"]) is True)
    t("　説明文を触ったときも見る",
      touches_hub(["scripts/hub_prose.json"]) is True)
    # ★★作る側の変更でも見る★★（2026-09-01・Codexの指摘1）＝
    #   直す前は材料のJSONだけ見ていたので、ひな型・並べ方・区分の判定を
    #   変えてページを作り直さなくても、点検が呼ばれなかった。
    t("★早見表：作る側そのものを変えたら見る★",
      touches_hub(["scripts/build_hub_pages.py"]) is True)
    t("★早見表：区分の判定を変えたら見る★",
      touches_hub(["scripts/page_decision.py"]) is True)
    t("　材料の読み取りを変えたときも見る",
      touches_hub(["scripts/safe_json.py"]) is True)
    # ★ランキングの狙い目の線は target_display で読む★（2026-10-25）
    t("★早見表：狙い目の線の読み方を変えたら見る★",
      touches_hub(["scripts/target_display.py"]) is True)
    t("★印のあるトップページを触ったら見る★",
      touches_hub(["index.html"]) is True)
    # ★ランキング上位10の恩恵の一言★（2026-11-07）＝置き場も、形を決める道具も早見表の材料
    t("★ランキングの一言の置き場を触ったら見る★",
      touches_hub(["assets/data/ranking-notes.json"]) is True)
    t("★ランキングの一言の形を決める道具を変えたら見る★",
      touches_hub(["scripts/ranking_note.py"]) is True)
    # ★設置の控えと道具（2026-11-09）＝ランキングから外す機種が変わる★
    t("★設置の控えが変わったら早見表を見る★",
      touches_hub(["assets/data/hall-presence.json"]) is True)
    t("★設置の道具が変わったら早見表を見る★",
      touches_hub(["scripts/hall_presence.py"]) is True)
    # ★記事データも材料（2026-11-09〜）＝新台は記事に狙い目が出ているかでランキングに入る・外れる★
    t("★お得な順の並び順が変わったら早見表を見る★",
      touches_hub(["assets/data/reset-ev-order.json"]) is True)
    t("★お得な順の道具が変わったら早見表を見る★",
      touches_hub(["scripts/reset_ev.py"]) is True)
    t("★記事データが変わったら早見表を見る（新台が入る・外れる）★",
      touches_hub(["assets/data/machine-details/hokuto.json"]) is True)
    t("★新台を入れる判定の道具が変わったら早見表を見る★",
      touches_hub(["scripts/target_projection.py"]) is True)
    t("　早見表そのものを手で書き換えたときも見る",
      touches_hub(["guide-ichiran.html"]) is True)
    t("★早見表：関係ない変更では見ない★",
      touches_hub(["scripts/pre_push_check.py", "README.md"]) is False)
    t("★早見表：似た名前に釣られない★",
      touches_hub(["assets/data/machines-old.json",
                   "guides/x.html", "myhub_prose.json"]) is False)
    t("　Windowsの区切りでも見る",
      touches_hub(["assets\\data\\machines.json"]) is True)
    t("　空やNoneが混ざっても落ちない",
      touches_hub([None, "", "guide-ichiran.html"]) is True)

    # ★★関所の本体が、点検を本当に呼んでいるか★★（2026-09-01・Codexの指摘2）
    #   ★引き金の試験だけでは、呼び出しを外したことに気づけない★
    import inspect as _insp37
    _msrc = _insp37.getsource(main)
    t("★早見表：関所の本体が点検を呼んでいる★"
      "／★呼び出しを外しても引き金の試験だけでは捕まらない★",
      "hub_check_problem(" in _msrc)
    # ★★呼んでいるだけでは足りない。届く位置にあるか★★
    #   （2026-09-01・Codexのレビュー30の指摘1）＝
    #   直す前は記事用の早期returnの後ろにあり、
    #   `build_hub_pages.py` だけの push では一度も流れなかった。
    t("★早見表：点検が記事の早期returnより前にある★"
      "／★後ろだと、作る側だけを変えた push で一度も流れない★",
      hub_check_reachable() == "")
    # ★★本体を1回通して、呼ばれることと失敗が伝わることを見る★★
    #   （2026-09-01・Codexのレビュー31の指摘1）＝
    #   順序の検査だけでは `if False:` で囲む壊し方などを捕まえられない。
    # ★1度だけ呼ぶ★（2026-09-02・Codexの指摘）＝
    #   本体を通す処理なので、2回呼ぶと副作用も2回。
    _hw = _check_hub_wiring()
    for _x in _hw:
        t("★関所の配線★ " + _x, False)
    t("★★関所の本体を1回通すと、早見表の点検が呼ばれ、失敗が伝わる★★",
      not _hw)
    _pw = _check_gate_wiring("build_machine_pages.py", "機種ページ")
    for _x in _pw:
        t("★関所の配線（機種ページ）★ " + _x, False)
    t("★★関所の本体を1回通すと、機種ページの点検も呼ばれ、失敗が伝わる★★（2026-11-10）", not _pw)
    t("★機種ページ：点検が赤なら push を止める・作る側を変えたら流す★",
      pages_check_problem(["scripts/build_machine_pages.py"], lambda a: (1, "古い")) != ""
      and pages_check_problem(["README.md"], lambda a: (1, "★呼ばれてはいけません★")) == ""
      and pages_check_problem(["assets/data/machine-details/x.json"], lambda a: (0, "一致")) == "")
    t("　点検が要らない変更では流さない（流したら失敗にする）",
      hub_check_problem(["README.md"],
                        lambda a: (1, "★呼ばれてはいけません★")) == "")
    t("★早見表：点検が赤なら push を止める★",
      hub_check_problem(["assets/data/machines.json"],
                        lambda a: (1, "古い")) != "")
    t("　点検が緑なら止めない",
      hub_check_problem(["assets/data/machines.json"],
                        lambda a: (0, "一致")) == "")

    # ★★狙い目の文の点検★★（2026-09-11）
    t("★狙い目：作る側を変えたら流す★",
      touches_target(["scripts/target_display.py"]) is True)
    t("★狙い目：記事データを変えたら流す★",
      touches_target(["assets/data/machine-details/hokuto.json"]) is True)
    t("★狙い目：描く側（ひな型）を変えたら流す★"
      "／★入れないと、予備生成器や所有権の印を壊しても点検が呼ばれない★",
      touches_target(["machine.html"]) is True)
    t("　関係ない変更では流さない",
      touches_target(["README.md"]) is False)
    t("★狙い目：関所の本体が点検を呼んでいる★",
      "target_check_problem(" in _msrc)
    _tw = _check_target_wiring()
    for _x in _tw:
        t("★関所の配線★ " + _x, False)
    t("★★関所の本体を1回通すと、狙い目の点検が呼ばれ、失敗が伝わる★★",
      not _tw)
    t("★狙い目：点検が赤なら push を止める★",
      target_check_problem(["assets/data/machines.json"],
                           lambda a: (1, "食い違い")) != "")
    t("　点検が緑なら止めない",
      target_check_problem(["assets/data/machines.json"],
                           lambda a: (0, "一致")) == "")

    # ★★カウンターの注記★★（2026-09-12）
    t("★注記：機種データを変えたら流す★",
      touches_note(["assets/data/machines.json"]) is True)
    t("★注記：どの注記が画面に出るかを決める側を変えたら流す★"
      "／★入れないと、重ね方を変えて件数を狂わせても点検が呼ばれない★",
      touches_note(["machine.html"]) is True)
    t("　関係ない変更では流さない",
      touches_note(["README.md"]) is False)
    t("★注記：関所の本体が点検を呼んでいる★",
      "note_check_problem(" in _msrc)
    _nw = _check_note_wiring()
    for _x in _nw:
        t("★関所の配線★ " + _x, False)
    t("★★関所の本体を1回通すと、注記の点検が呼ばれ、失敗が伝わる★★",
      not _nw)
    t("★注記：点検が赤なら push を止める★",
      note_check_problem(["assets/data/machines.json"],
                         lambda a: (1, "食い違い")) != "")
    t("　点検が緑なら止めない",
      note_check_problem(["assets/data/machines.json"],
                         lambda a: (0, "一致")) == "")

    # ★★照合を求める範囲★★（2026-08-28・実際に push が止まった）
    t("★★記事を書き換えたコミットには照合を求める★★",
      touches_articles(["assets/data/machine-details/dmm_5086.json"]) is True)
    t("　機種一覧を書き換えた場合も同じ",
      touches_articles(["assets/data/machines.json"]) is True)
    t("　公開ページを書き換えた場合も同じ",
      touches_articles(["machines/dmm_5089/index.html"]) is True)
    t("★★スクリプトだけの変更には照合を求めない★★"
      "／★求めていたので、夜のタスクを直すコミットが push できなかった★",
      touches_articles(["scripts/pre_push_check.py",
                        "scripts/mutation_check.py"]) is False)
    t("　似た名前でも、記事の置き場でなければ求めない",
      touches_articles(["assets/data/machines-backup.json",
                        "assets/css/practical.css"]) is False)

    # ★★GitHubと同じ条件でも試験を通す★★（2026-09-20・運営者の判断）
    #   ★2026-09-18に実際にやらかした型★＝試験がリポジトリの外の控えを
    #   読んでいると、手元は緑・GitHubだけ赤になる。
    #   ★通信も実行もしない形で確かめる★＝走らせる役を差し替える。
    _calls = []

    class _R:
        def __init__(self, code, out=""):
            self.returncode, self.stdout, self.stderr = code, out, ""

    def _fake(bad_names):
        def _run(args, env):
            _calls.append((list(args), dict(env)))
            name = os.path.basename(str(args[-2] if len(args) > 2 else args[-1]))
            if any(b in str(args) for b in bad_names):
                return _R(1, "❌ ★★見出し付きの天井も読む★★\n43/44 合格\n")
            return _R(0, "44/44 合格\n")
        return _run

    # ★★無人の日は、壊し方の仕組みへ足すだけ★★（2026-09-21・運営者の判断A）
    _ADD = "+    {\"why\": \"新しい壊し方\"},"
    _DEL = "-    {\"why\": \"前からある壊し方\"},"
    t("★★無人の日に、壊し方の行が消えていたら止める★★"
      "（★自己修正で触ってよいのは足すことだけ★）",
      "消えています" in append_only_problem(
          ["scripts/mutation_check.py"],
          diff_of=lambda p: _ADD + "\n" + _DEL, unattended=True))
    t("　足すだけなら通す",
      append_only_problem(["scripts/mutation_check.py"],
                          diff_of=lambda p: _ADD, unattended=True) == "")
    t("★人が動かした日は見ない★（自己修正の条件は無人タスクの話）",
      append_only_problem(["scripts/mutation_check.py"],
                          diff_of=lambda p: _DEL, unattended=False) == "")
    t("★★守るのは壊し方の仕組みだけ★★"
      "（★承認の記録まで禁止すると、毎朝の記事直しが全部止まる★・実測）",
      append_only_problem(["assets/data/template-approval.json",
                           "scripts/grow_machine.py"],
                          diff_of=lambda p: _DEL, unattended=True) == "")
    t("★差分を読めないときは止める★（足すだけか確かめられない）",
      "読めません" in append_only_problem(
          ["scripts/mutation_check.py"],
          diff_of=lambda p: None, unattended=True))
    # ★どの合図で効かせているか★（罠⓸＝出口の無い関所を作らないため）
    #   ★「今日無人が動いたか」で効かせてはいけない★＝更新タスクは毎朝動くので
    #   事実上いつも効き、対話セッションが壊し方を1行消すだけで止まる。
    import inspect as _insp2
    _src = _insp2.getsource(main)
    t("★足すだけの決まりは「いま動いているか」で効かせる★",
      "append_only_problem(changed, unattended=_lock_is_live())" in _src)
    t("　「今日動いたか」を合図にしていない",
      "unattended_today" not in _src)
    t("　合図は task_guard の1か所から取る",
      "_tg.lock_is_live()" in _insp2.getsource(_lock_is_live))

    # ★★関所の本体を1回通す★★（罠③＝関数だけの試験では、`ng` へ入れる行を
    #   消しても緑のまま。実際に2026-09-20、押し出しの関所が自分で止めた）
    _cw = _check_ci_like_wiring()
    for _x in _cw:
        t("★関所の配線★ " + _x, False)
    t("★★関所の本体を1回通すと、GitHubと同じ条件の試験が呼ばれ、"
      "失敗が伝わる★★", not _cw)

    _calls.clear()
    _ok = _ci_like_problems(["scripts/adoption_basis.py"], run=_fake([]))
    t("★★GitHubと同じ条件で通れば、何も言わない★★", _ok == [])
    t("　控えを先に作ってから試験を流す（GitHubと同じ手順）",
      bool(_calls) and "confirmed_values.py" in " ".join(_calls[0][0])
      and "--init" in _calls[0][0])
    t("　控えの置き場を一時の場所へ向けている（本番の控えを見せない）",
      bool(_calls) and _calls[0][1].get("UCHIDOKORO_DOCS")
      and _calls[0][1]["UCHIDOKORO_DOCS"] != _lp.DOCS)
    _ng = _ci_like_problems(["scripts/adoption_basis.py"],
                            run=_fake(["adoption_basis"]))
    t("★★落ちたら、どのスクリプトかと落ちた行を出す★★",
      len(_ng) >= 2 and "adoption_basis.py" in _ng[0]
      and "見出し付きの天井" in _ng[0])
    t("　直し方（外の控えを読んでいないか）も出す",
      any("リポジトリの外の控え" in x for x in _ng))
    t("　スクリプト以外は見ない",
      _ci_like_problems(["assets/data/machines.json"],
                        run=_fake(["machines"])) == [])
    t("　実在しないスクリプトは飛ばす（消したファイルで止めない）",
      _ci_like_problems(["scripts/zzz_no_such_file.py"],
                        run=_fake(["zzz"])) == [])
    # ★試験を持たないスクリプトは飛ばす★（GitHubでも動かないため）
    t("　試験を持たないスクリプトは飛ばす",
      _ci_like_problems(["scripts/__init__.py"], run=_fake(["__init__"]))
      == [] if os.path.exists(os.path.join(BASE, "scripts", "__init__.py"))
      else True)
    # ★★この関数を実際に呼ぶ★★（2026-08-30・Codexの指摘＋自分で踏んだ）
    #   判断を gate_active() へ切り出したとき、消し忘れた局所変数のせいで
    #   ★push しようとした瞬間に例外★になった。
    #   ここが試験で一度も通っていなかったので、誰も気づかなかった。
    try:
        _verified_range()
        t("★★push前の照合の判断が、例外なく最後まで動く★★"
          "（＝切り出しの消し残しで push が落ちた）", True)
    except Exception as e:                                   # noqa: BLE001
        t(f"★★push前の照合の判断が動く★★（{type(e).__name__}: {e}）", False)

    # ★判断そのものも直接たたく★（記事コミットの有無に左右されない）
    t("★手だけの日は照合を求めない★",
      gate_active({"day": {"date": _TODAY, "had_unattended": False},
                   "tasks": {"u": {"run_date": _TODAY,
                                   "guard_slug": "x"}}}, _TODAY)[0] is False)
    t("★無人がいた日は照合を求める★",
      gate_active({"day": {"date": _TODAY, "had_unattended": True},
                   "tasks": {"u": {"run_date": _TODAY,
                                   "guard_slug": "x"}}}, _TODAY)[0] is True)
    # ★★手作業の記録は日をまたいでも生きる★★（2026-08-31・台帳#527）
    t("★★手作業の記録があれば、そのコミットは照合済みとして通す★★"
      "（--no-verify の置き換え）",
      "abc1234" in gate_active(
          {"day": {"date": _TODAY, "had_unattended": True},
           "manual_commits": [{"commit": "abc1234", "why": "運営者の指示"}],
           "tasks": {"u": {"run_date": _TODAY, "guard_slug": "x"}}},
          _TODAY)[1])
    t("　昨日の手作業の記録も生きている（日で消えない）",
      "abc1234" in gate_active(
          {"day": {"date": "1999-01-01"},
           "manual_commits": [{"commit": "abc1234", "why": "運営者の指示"}]},
          _TODAY)[1])
    t("　記録に無いコミットは照合済みにしない",
      "zzz9999" not in gate_active(
          {"day": {"date": _TODAY, "had_unattended": True},
           "manual_commits": [{"commit": "abc1234", "why": "運営者の指示"}],
           "tasks": {"u": {"run_date": _TODAY, "guard_slug": "x"}}},
          _TODAY)[1])
    t("★目印が無い古い記録は照合を求める★（fail-closed）",
      gate_active({"day": {"date": _TODAY},
                   "tasks": {"u": {"run_date": _TODAY,
                                   "guard_slug": "x"}}}, _TODAY)[0] is True)

    # ★★CIと本番でPythonの版がそろっているか★★
    #   （2026-09-03・Codexの6回目の指摘3。★違うとUnicodeの表が違い、
    #     事前CIが緑でも本番だけ落ちる★＝このプロジェクトが3回やられた型）
    t("★★CIと本番でPythonの版がそろっている★★"
      "（違うとUnicodeの表が違い、事前CIが緑でも本番だけ落ちる）",
      python_version_problem(workflow_python_versions()) == "")
    t("　（対照）ずれていたら止める",
      "版が違います" in python_version_problem({"a": "3.12", "b": "3.13.5"}))
    t("　読めないときも「大丈夫」にしない（fail-closed）",
      python_version_problem({"a": None, "b": "3.13.5"}) != "")
    t("　同じならそろっていると言う",
      python_version_problem({"a": "3.13.5", "b": "3.13.5"}) == "")
    with open(os.path.abspath(__file__), encoding="utf-8") as _f_pv:
        _src_pv = _f_pv.read()
    t("★本体が、この見張りを本当に呼んでいる★"
      "（呼び出しを外しても関数の試験は緑のまま＝罠③）",
      _src_pv.count("python_version_problem(workflow_python_versions())") >= 2)

    # ★★読む側（workflow_python_versions）も試す★★（2026-09-04）
    #   ★ここまでの試験は python_version_problem に辞書を直に渡していた★ので、
    #   **読む側を壊しても全部緑のまま**だった（壊し方12がそれを見つけた）。
    #   罠④の形＝狙った守り（ちょうど1件でなければ「分からない」に倒す）を
    #   一度も通らない試験しか無かった。
    #   ★偽の読み手を渡して、読む側だけを単独で試す★
    _PV_A = ".github/workflows/pages-rehearsal.yml"
    _PV_B = ".github/workflows/publish-pages.yml"

    def _pv_read(body):
        def _r(rel):
            return body.get(rel, "")
        return _r

    t("★設定がちょうど1件なら、その版を返す★",
      workflow_python_versions(_pv_read({
          _PV_A: 'jobs:\n  build:\n    python-version: "3.13.5"\n',
          _PV_B: 'jobs:\n  deploy:\n    python-version: "3.13.5"\n',
      })) == {_PV_A: "3.13.5", _PV_B: "3.13.5"})

    t("★★設定が2件あるときは「分からない」に倒す★★"
      "（先頭を採ると、増えたジョブのずれが黙って緑になる）",
      workflow_python_versions(_pv_read({
          _PV_A: ('jobs:\n  build:\n    python-version: "3.13.5"\n'
                  '  extra:\n    python-version: "3.12"\n'),
          _PV_B: 'jobs:\n  deploy:\n    python-version: "3.13.5"\n',
      }))[_PV_A] is None)

    t("★コメントに書いてある版は読まない★"
      "（実際の設定ではなくコメントを読むと、ずれが緑になる）",
      workflow_python_versions(_pv_read({
          _PV_A: ('jobs:\n  build:\n'
                  '    # 旧確認用 python-version: "3.12"\n'
                  '    python-version: "3.13.5"\n'),
          _PV_B: 'jobs:\n  deploy:\n    python-version: "3.13.5"\n',
      }))[_PV_A] == "3.13.5")

    t("★設定が1件も無ければ「分からない」に倒す★（fail-closed）",
      workflow_python_versions(_pv_read({
          _PV_A: 'jobs:\n  build:\n    # python-version: "3.13.5"\n',
          _PV_B: 'jobs:\n  deploy:\n    python-version: "3.13.5"\n',
      }))[_PV_A] is None)

    def _pv_bad(rel):
        if rel == _PV_A:
            raise OSError("読めません")
        return 'jobs:\n  deploy:\n    python-version: "3.13.5"\n'

    t("★読めないときも「分からない」に倒す★",
      workflow_python_versions(_pv_bad)[_PV_A] is None)

    ng = ok.count(False)
    print(f"{len(ok) - ng}/{len(ok)} 合格")
    return 1 if ng else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="push前の検査")
    ap.add_argument("--always", action="store_true")
    ap.add_argument("--selftest", action="store_true",
                    help="この関所自身の試験（出力の文字の扱いを確かめる）")
    ap.add_argument("--echo-check", action="store_true",
                    help="★試験が内側から呼ぶ★＝合格の記号を書けるか試すだけ")
    a = ap.parse_args()
    if not (a.echo_check or a.selftest):
        # ★git が渡す「今回 push する参照」を読む★（無ければ空）
        global _RANGES
        try:
            _RANGES = push_ranges("" if sys.stdin.isatty() else sys.stdin.read())
        except Exception:                  # noqa: BLE001
            _RANGES = []
    if a.echo_check:
        # ★合格の記号を書くだけ★（書けなければ例外で終了コードが1になる）
        print("✅❌★ 監査が使う記号")
        return 0
    if a.selftest:
        return _selftest()

    # ★Codexへの未報告をpushの直前に必ず目に入れる★（2026-08-09）
    #   「作ったら報告する」は鉄則1bにもメモリにも書いてあるのに、
    #   この日また言われるまで動けなかった。覚え直すのではなく、
    #   **忘れようのない場所（pushの瞬間）に出す**。
    #   ★止めはしない★＝当日中のpushは別の鉄則（未pushで残すと夜の公開が止まる）。
    _warn_unreported()

    # ★★照合を通っていないコミットは push させない★★（2026-08-21・Codex依頼249）
    #   verify-commit を作っても、push側が見ていなければ素通りできた。
    #   ★対象は「無人タスクが照合の記録を残している場合」だけ★
    #   （対話セッションの手作業まで止めると、当日中にpushする鉄則が守れない）
    unverified = _verified_range()
    if unverified:
        print()
        print("★★関所の照合を通っていないコミットがあります★★")
        for x in unverified[:5]:
            print("   " + x)
        print("   → 無人タスクなら: python scripts/task_guard.py verify-commit "
              "--task <タスク> --slug <機種> --commit <コミット>")
        print("   → 手作業なら: python scripts/task_guard.py manual-commit "
              "--commit <コミット> --why-file <理由を書いたファイル>")
        print("   （★--no-verify で迂回しないこと★＝あれは後段の監査まで外します）")
        print("   （関所が見た内容と、実際にpushする内容が同じかを確かめてください）")
        print()
        return 1

    changed = _changed_paths()
    # ★★gitに聞けなかったら止める★★（2026-08-28・Codexの13回目）
    #   ★「分からない」を「変更が無い」と読まない★＝
    #   読み違えると、検査を全部飛ばして push できてしまう。
    if git_unknown():
        print()
        print("★★gitに聞けませんでした★★（何を push するのか分かりません）")
        for _q in git_unknown()[:4]:
            print("   git " + _q)
        print("   → 相手の指紋が手元に無い（fetch していない）ことがあります。"
              "`git fetch` を試してから、もう一度 push してください")
        print("★pushを止めました★")
        return 1
    hit = [p for p in changed if any(p.startswith(w) or p == w for w in WATCH)]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    ng = []
    # ★★触ったスクリプトの守りを、実際に壊して試す★★（2026-08-28）
    #   ★きっかけ★＝守りを手前に足したせいで奥の守りの試験が消え、
    #   それを見落として push し、★GitHubのCIが実際に赤くなった★。
    #   道具は正しく「★NG」と出していたのに、こちらが読み違えた。
    #   ★人の注意では止まらないので、機械に止めさせる★。
    #   ★全部回すと数分かかる★ので、**触ったファイルの分だけ**回す。
    _touched = sorted({p for p in changed
                       if p.startswith("scripts/") and p.endswith(".py")})
    if _touched:
        print()
        print("--- 壊し方（触ったスクリプトの分だけ） ---")
        print("   対象: " + " / ".join(_touched))
        _mf = subprocess.run(
            [sys.executable, os.path.join(BASE, "scripts", "mutation_check.py"),
             # ★時間のかかるものは飛ばす★（2026-08-28・push が10分で切れた）
             #   ★飛ばした件数は必ず出る★ので「全部OK」には見えない。
             #   飛ばした分は CI と、手元で全部回したときに見る。
             #   ★4組に分けて同時に流す★（2027-01-01・件数は同じ。1件ずつだと90分かかった日がある）
             "--fast", "--jobs", "4", "--files", ",".join(_touched)],
            cwd=BASE, capture_output=True, text=True, encoding="utf-8",
            errors="replace", env=env)
        for _l in (_mf.stdout or "").splitlines():
            if _l.startswith("  ★ND") or _l.startswith("  ★NG") \
                    or _l.startswith("❌") or "組に分けて" in _l \
                    or "守られていません" in _l or "試したものは" in _l \
                    or "飛ばしました" in _l \
                    or "試験はありません" in _l:
                print("   " + _l.strip())
        if _mf.returncode != 0:
            print("★★守りを壊しても、試験が赤くなりません★★"
                  "（その守りを見ている試験がありません）")
            print("   → 手前に別の守りを足したせいで、"
                  "奥の守りを一度も試さなくなっていないか確かめてください")
            ng.append("壊し方（触った分）")
        # ★★GitHubと同じ条件でも試験を通す★★（2026-09-20・運営者の判断）
        #   ★なぜ要るか（2026-09-18に実際にやらかした）★＝
        #   試験が**リポジトリの外にある控え**の実データを読んでいると、
        #   手元は緑・GitHubだけ赤になる。★この関所も、壊し方を確かめる
        #   道具も、本番の控えをそのまま使う★（控えごと移すと「壊す前から
        #   赤い」になるため）＝**原理的に素通りする型**だった。
        #   その日は運営者にエラーメールが2通届いた。
        #   ★通っている正規の押し出しを止めないことを先に数えた★＝
        #   試験がある108本のうち106本が通る（落ちる2本は
        #   CIでも壊し方の道具でも動かしていない）。
        for _l in _ci_like_problems(_touched):
            print("   " + _l)
            ng.append("GitHubと同じ条件の試験")
    # ★★無人タスクは、壊し方の仕組みへ「足す」ことしかできない★★
    #   （2026-09-21・運営者の判断＝自己修正の条件③と⑤の食い違いを解く）
    #   ★守るのは `mutation_check.py` だけ★＝ほかまで禁止すると
    #   毎朝の記事直しが止まる（実測して決めた）。
    #   ★★合図は「いま動いているか」★★＝「今日動いたか」で効かせていたら、
    #   毎朝5:05の更新タスクが毎日動くので**事実上いつも効き**、
    #   対話セッションが壊し方を1行消すだけで押し出しが止まった
    #   （★守りが移れば壊し方も移すしかないので出口が無い★・自分で踏んだ）。
    _ao = append_only_problem(changed, unattended=_lock_is_live())
    if _ao:
        print()
        print("   " + _ao)
        ng.append("壊し方の仕組みは足すだけ")
    # ★★早見表（ハブ4ページ）が古いままでないか★★（2026-09-01新設）
    #   ★実際に起きたこと★＝machines.json を並べ替えたのに
    #   `build_hub_pages.py --legacy` を流さず、早見表が古いまま残り、
    #   ★CIが3回続けて赤くなった★（運営者にだけエラーメールが届く）。
    #   ★手元では気づけなかった★＝この関所が見ていなかった。
    #
    #   ★★記事の検査より前に流す★★（2026-09-01・Codexのレビュー30の指摘1）
    #   ★直す前は下の「記事データの変更なし → return 0」より後ろに置いていた★ので、
    #   `build_hub_pages.py` だけを変えた push では**一度も到達しなかった**
    #   ＝「作る側の変更でも見る」と書いた引き金が、実際には効いていなかった。
    def _hub_run(args):
        r = subprocess.run(
            [sys.executable, os.path.join(BASE, "scripts", args[0])]
            + list(args[1:]),
            cwd=BASE, capture_output=True, text=True, encoding="utf-8",
            errors="replace", env=env)
        return r.returncode, (r.stdout or "")

    _hub_ng = hub_check_problem(changed, _hub_run)
    if _hub_ng:
        ng.append(_hub_ng)
    # ★機種ページも同じ場所で見る★（2026-11-10）
    _pg_ng = pages_check_problem(changed, _hub_run)
    if _pg_ng:
        ng.append(_pg_ng)

    # ★★狙い目の文も、早見表と同じ場所で見る★★（2026-09-11）
    #   ★記事の早期returnより前★＝`target_display.py` だけを変えた push でも流す。
    _td_ng = target_check_problem(changed, _hub_run)
    if _td_ng:
        ng.append(_td_ng)

    # ★★カウンターの注記も同じ場所で見る★★（2026-09-12）
    _nt_ng = note_check_problem(changed, _hub_run)
    if _nt_ng:
        ng.append(_nt_ng)

    # ★★手順書（スキル・無人タスク）の監査は毎回流す★★
    #   （2026-09-01・Codexのレビュー30の指摘3）
    #   ★記事の変更が無くても流す★＝手順書はスクリプトだけの変更でも古くなる。
    #   ★`--required` を付ける★＝この機械では置き場が在るはずなので、
    #   置き場ごと消えたときに「別PC」と読み違えて黙らないため。
    #   ★一瞬で終わる★ので、関所が重くなる心配はない（罠㉓）。
    _sk = subprocess.run(
        [sys.executable, os.path.join(BASE, "scripts", "audit_site.py"),
         "--skill-audit", "--required"],
        cwd=BASE, capture_output=True, text=True, encoding="utf-8",
        errors="replace", env=env)
    # ★流れたことを必ず見せる★（2026-09-01）＝
    #   直す前は失敗したときしか何も出さなかったので、
    #   ★呼び出しが消えても、届かない位置にあっても画面は同じ★だった。
    for _l in (_sk.stdout or "").strip().splitlines():
        print("   " + _l)
    if _sk.returncode != 0:
        ng.append("手順書の監査")
    if ng:
        print()
        print("★pushを止めました★ 失敗: " + " / ".join(ng))
        return 1
    if not a.always and not hit:
        print("pre-push: 記事データの変更なし（記事の検査は流しません）")
        return 0
    if hit:
        print(f"pre-push: 記事データの変更 {len(hit)} 件 → 検査を流します")

    # ★★古い読み込み結果を無効にする★★（2026-08-27・2回踏んだ）
    #   Pythonは「元の日時（秒）と大きさ」だけで作り直すかを決めるので、
    #   ★大きさが変わらない直しを同じ秒のうちに書くと、古い結果が使われる★
    #   ＝直したのに直っていない状態のまま、検査が緑になる。
    #   ★中身は1文字も変えない★（日時だけ）。
    for _f in glob.glob(os.path.join(BASE, "scripts", "*.py")):
        try:
            os.utime(_f, None)
        except OSError:
            pass                       # ★触れなくても検査は続ける★
    for name, cmd in (("crosscheck_gates", ["crosscheck_gates.py"]),
                      ("audit_site", ["audit_site.py"])):
        r = subprocess.run([sys.executable, os.path.join(BASE, "scripts", *cmd)],
                           cwd=BASE, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=env)
        tail = "\n".join((r.stdout or "").strip().splitlines()[-6:])
        print(f"--- {name} (exit={r.returncode}) ---")
        print(tail)
        if r.returncode != 0:
            ng.append(name)
    # ★★CIと本番でPythonの版がそろっているか★★（2026-09-03・Codexの6回目）
    #   ★違うとUnicodeの表が違い、事前CIが緑でも本番だけ落ちる★
    _pv = python_version_problem(workflow_python_versions())
    if _pv:
        print()
        print(_pv)
        ng.append("Pythonの版")
    # ★★壊し方の目印が消えていないか★★（2026-08-27・実際に2回やった）
    #   ★試験は走らせない★＝目印の文字が実在するか数えるだけ（一瞬で終わる）。
    #   `ci_repro` の赤を読まずに push して、CIを落としたのがこの型。
    _mut = subprocess.run(
        [sys.executable, os.path.join(BASE, "scripts", "mutation_check.py"),
         "--selftest"],
        cwd=BASE, capture_output=True, text=True, encoding="utf-8",
        errors="replace", env=env)
    if _mut.returncode != 0:
        print()
        print("★★壊し方の目印が消えています★★（CIが必ず落ちます）")
        for _l in (_mut.stdout or "").splitlines():
            if _l.startswith("❌") or "合格" in _l:
                print("   " + _l)
        print("   → 直した場所に合わせて mutation_check.py の目印を直してください")
        ng.append("壊し方の目印")
    if ng:
        print()
        print("★pushを止めました★ 失敗: " + " / ".join(ng))
        print("  記事の文言を変えると台帳のALLOWが外れ、公開対象から外れます。")
        print("  想定値を直すか文言を戻すかを判断してから、もう一度 push してください。")
        return 1
    print("pre-push: 検査OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
