#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""★CIが流す検査を、手元でCIと同じ条件で再現する★（2026-08-21新設）

## なぜ要るのか

2026-08-21、CIが3回続けて落ちた。どれも**手元では通るのにCIで落ちる**型だった。

  ①`before_commit` の「変更が無ければコミットさせない」
    → CIは作業ツリーが綺麗なので必ず引っかかる。手元は編集中で汚れていて通った
  ②`grow_machine --selftest` が本物の名鑑を取りに行く
    → CIは通信できないので落ちる。手元は通信できるので数分待たされるだけ
  ③`material_contract --check` が依存の増加で止める
    → `--approve` を忘れていた。手元では `--selftest` しか流していなかった

★共通しているのは「手元とCIで条件が違う」こと★。
毎回コミットしてから気づくのは遅い。**push する前に同じ条件で試す**。

## 何をするか

  ・`.github/workflows/pages-rehearsal.yml` の Self-tests から**実際のコマンドを読む**
    （手で並べ直さない＝ワークフローが増えたら自動で追随する）
  ・★通信を断つ★（sitecustomize で socket の接続を塞ぐ）
  ・作業ツリーが綺麗な写しで流す（`--clone` を付けたとき）
  ・落ちたものだけ、出力の末尾を見せる

## 使い方

    python scripts/ci_repro.py              # いまの作業ツリーで
    python scripts/ci_repro.py --clone      # 綺麗な写しを作って（CIに最も近い）
    python scripts/ci_repro.py --audits     # Repository audits も流す
    python scripts/ci_repro.py --selftests-only [--jobs 4]
        # ★自己試験の段だけ★を、写しを分けて同時に流す（壊し方の段は push の関所とCIに任せる）
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

# ★★自分の出力は必ず utf-8★★（2026-08-24・自分で踏んだ）
#   ★結果をファイルへ落とすと、Windowsの既定（cp932）で書かれる★。
#   それを utf-8 として読むと日本語が化け、
#   ★「★NG」を探しても見つからず「NGなし」と誤読する★（実際にやった）。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:                                            # noqa: BLE001
    pass

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF = os.path.join(BASE, ".github", "workflows", "pages-rehearsal.yml")

# ★通信を断つ差し込み★（Pythonが起動時に必ず読む名前）
# ★★外へは出さない。ただし自分自身（localhost）は通す★★（2026-08-22）
#   ★直す前に起きていたこと★＝localhost まで塞いでいたので、
#   「公開したページを実際にHTTPで引いて確かめる」試験が
#   ★ci_repro では絶対に通らなかった★（毎回1件が赤）。
#   ＝**CIでは通るのに手元の再現では落ちる**という、
#   ci_repro の存在意義そのものに反する食い違いだった。
#   本物のCIは localhost の簡易サーバを普通に使えるので、そちらへ合わせる。
#
#   ★外部への通信は今までどおり止める★＝
#   CIは通信できない前提で組んであり、そこは変えない。
BLOCK = (
    "import socket\n"
    "_real_conn = socket.socket.connect\n"
    "_real_create = socket.create_connection\n"
    "_LOCAL = ('127.0.0.1', '::1', 'localhost')\n"
    "def _is_local(addr):\n"
    "    try:\n"
    "        return str(addr[0]) in _LOCAL\n"
    "    except Exception:\n"
    "        return False\n"
    "def _conn(self, addr, *a, **k):\n"
    "    if _is_local(addr):\n"
    "        return _real_conn(self, addr, *a, **k)\n"
    "    raise OSError('通信は禁止（CI再現）')\n"
    "def _create(addr, *a, **k):\n"
    "    if _is_local(addr):\n"
    "        return _real_create(addr, *a, **k)\n"
    "    raise OSError('通信は禁止（CI再現）')\n"
    "socket.socket.connect = _conn\n"
    "socket.create_connection = _create\n"
)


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


# ★「この行は python を動かしているか」を単語で見る★（2026-08-31）
#   `PYTHONUTF8=1 python a.py` / `timeout 30 python a.py` /
#   `cd x && python a.py` を見つけるため。
#   ★`python` を含む語（pythonpath 等）に当たらないように前後を切る★
# ★★道つきの呼び出しも見つける★★（2026-08-31・Codexの4回目のP2）
#   ★直す前は / の直後を対象外にしていた★ので、
#     /usr/bin/python scripts/a.py
#     ./venv/bin/python scripts/a.py
#   が検出できず、また黙って飛んでいた
#   （前回と同じ型の穴を残していた）。
#   ★python_helper.py のような語には当たらない★（後ろが文字なら外す）。
_RUNS_PY = re.compile(r"(?<![\w.-])python[0-9.]*(?![\w])")


def _scan_block(lines: list, step: str) -> tuple:
    """ステップの中の行を分類する。返すもの: (実行する行, 読めない行)

    ★読めない行を黙って飛ばさない★（2026-08-31・Codexの3回目のP2）＝
    直す前は `python ` で始まる行だけを拾っていたので、
    前置きのある呼び出しは**そもそも届かず**、赤にもならなかった
    ＝★その検査を飛ばしたまま「全部通りました」と言っていた★。
    """
    out, bad, inside = [], [], False
    for ln in lines:
        if re.match(r"\s*- name: " + re.escape(step) + r"\s*$", ln):
            inside = True
            continue
        if not inside:
            continue
        if re.match(r"\s*- name: ", ln):
            break
        s = ln.strip()
        if not s or s.startswith("#"):
            continue                      # 空行とコメントは読み飛ばす
        if s.startswith("python "):
            out.append(s)
            continue
        # ★コメントの中で python の話をしているだけの行は数えない★
        head = s.split(" #")[0]
        if _RUNS_PY.search(head):
            bad.append(s)
    return out, bad


def _commands(step: str) -> tuple:
    """ワークフローの指定ステップから python コマンドを読む。

    返すもの: (実行する行, 読めない行)
    """
    if not os.path.isfile(WF):
        return [], []
    return _scan_block(
        open(WF, encoding="utf-8").read().splitlines(), step)


# ★★壊して確かめる試験は、CIでは4台で分担している★★（2026-11-07）
#   ★この道具も同じ分け方で回す★＝台ごとに1回ずつ、MUT_SHARD を入れて流す
#   （1回で全部を流すと、1本の制限時間 1800秒 を必ず超える＝手元では52分かかった）。
#   ★台の数は mutation_check.SHARDS から読む★（ここに書き写さない）。
MUT_STEP = "Mutation checks"


def mutation_groups(cmds: list, shards: int) -> tuple:
    """分担の工程の行 → ([(環境変数, 台の番号)…], 問題の文)

    ★分担つきの呼び出しがちょうど1本であること★＝無い・2本ある、は
    この道具が CI と同じものを流せない形なので止める（黙って飛ばさない）。
    """
    names = []
    for c in cmds:
        m = re.search(r"--shard-env\s+(\S+)", c)
        if m:
            names.append(m.group(1))
    if len(names) != 1:
        return [], f"分担つきの呼び出しが {len(names)} 本あります（1本のはず）"
    if not isinstance(shards, int) or shards < 1:
        return [], "台の数が読めません"
    return [(names[0], str(k)) for k in range(1, shards + 1)], ""


# ★ワークフローの行は「シェルの文」★（2026-08-31・自分で踏んだ）
#   `python x.py > cc.log 2>&1 || rc=1` をそのまま argv にしていたので、
#   `>` `2>&1` `||` `rc=1` が**引数として**渡っていた。
#   ＝argparse の厳しいスクリプトは必ず落ち、★毎回1本、嘘の赤が出ていた★。
#   ＝argparse の緩いスクリプトは落ちないが、ゴミの引数つきで走っていた。
#   ★CIの再現なのに、CIと違うものを動かしていた★ので、
#   この道具の答えそのものが信用できなかった。
_STOP = (">", ">>", "<", "<<", "|", "||", "&&", ";", "&",
         "2>", "1>", "&>", "2>&1", "1>&2")
# ★引数の中に混ざっていたら、この道具では再現できない★
#   （`python a.py|b` のように空白が無いと、切れ目として現れない）
_META = "|&;<>"


def argv_of(cmd: str) -> list:
    """シェルの文から argv を取り出す（作れないときは空）。

    ★引用符は shlex に任せる★（2026-08-31・Codexの指摘）＝
    直す前は空白で切っていたので、
      python scripts/check_duplicate.py --name "存在しない機種テスト用XYZ"
    が **引用符ごと** 引数に渡っていた＝★すでにCIと違うものを動かしていた★。
    """
    return _parse(cmd)[0]


def argv_problem(cmd: str, args: list) -> str:
    """argv として使えないなら理由を返す（使えるなら空文字）。

    ★読み取れない行を黙って飛ばさない★＝飛ばした検査は
    「守っている」ことにならない（CLAUDE.md「無ければ飛ばすで逃げない」）。
    ★再現できない書き方は、通さずに赤にする★＝
    パイプ・入力のリダイレクト・複数コマンド・変数の前置き・置換・行の継続。
    """
    why = _parse(cmd)[1]
    if why:
        return why
    if len(args) < 2 or args[0] != "python":
        return f"ワークフローの行から argv を作れません: {str(cmd)[:70]}"
    return ""


def _tail_ok(rest: list) -> bool:
    """コマンドのあとに許すのは「出力のリダイレクト」と `|| rc=1` だけ。"""
    r = list(rest)
    if r[:1] and r[0] in (">", ">>"):
        if len(r) < 2 or r[1] in _STOP:
            return False
        r = r[2:]
    if r[:1] == ["2>&1"]:
        r = r[1:]
    if r[:2] == ["||", "rc=1"]:
        r = r[2:]
    return not r


def _parse(cmd: str) -> tuple:
    """(argv, 理由) を返す。理由が空文字なら argv を使ってよい。"""
    import shlex
    raw = str(cmd or "").strip()
    for ng, why in ((chr(96), "バッククォート"), ("$(", "コマンド置換"),
                    ("${", "変数の展開"), (" #", "コメント")):
        if ng in raw:
            return [], f"シェルの{why}があるので再現できません: {raw[:60]}"
    if raw.endswith(chr(92)):
        return [], f"行が次へ続いているので再現できません: {raw[:60]}"
    try:
        toks = shlex.split(raw, posix=True)
    except ValueError as e:                # noqa: BLE001
        return [], f"引用符が閉じていません: {e}"
    args, rest = [], []
    for i, t in enumerate(toks):
        if t in _STOP:
            rest = toks[i:]
            break
        args.append(t)
    for a in args:
        if any(ch in a for ch in _META):
            return [], f"引数にシェルの記号が混ざっています: {a[:40]}"
    if not _tail_ok(rest):
        return [], ("この道具では再現できないシェルの書き方です: "
                    + " ".join(rest)[:50])
    return args, ""


# ★1つのコマンドに許す時間★（2026-08-31・台帳#530）
#   ★600秒では足りない★＝壊し方が250通りに増え、
#   壊し方の道具（--fast）が手元（Windows）で600秒に届くようになった。
#   ＝★1本が必ず赤くなる★＝今朝直したばかりの
#   「嘘の赤で本物の赤が埋もれる」状態に戻ってしまう。
#   ★実測★＝GitHub（Linux）の「Self-tests」の工程全体が851秒。
#   ハングを捕まえる役目は残る（通信を塞いでいるので、
#   本当に待つ処理は永久に終わらない）。
_LIMIT = 1800


def _run(cmds: list, root: str, no_net: bool, extra_env=None) -> list:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", **(extra_env or {})}
    # ★★控えの有無という食い違い★★（2026-08-24・実際にCIが2回赤くなった）
    #   ★手元には控えがあり、CIの機械には無い★。
    #   OSの違いは手元では再現できないが、**これは再現できる**。
    if os.environ.get("UCHI_EMPTY_DOCS") and "UCHIDOKORO_DOCS" not in (extra_env or {}):
        import tempfile as _tf2
        env["UCHIDOKORO_DOCS"] = _tf2.mkdtemp(prefix="ci_empty_docs_")
    sc = None
    if no_net:
        # ★★リポジトリの中に置かない★★（2026-08-24・自分で踏んだ）
        #   ★直す前は root（＝作業ツリー）に sitecustomize.py を作っていた★。
        #   この道具を強制終了すると片付けが走らず、**通信を塞ぐファイルが
        #   リポジトリに居座る**。python -c や python -m を作業場所から
        #   動かすと読み込まれるので、★通信できない理由が分からなくなる★。
        #   （実際に残っていたのを git status で見つけた）
        #   別の場所に置いて、そこだけを見せれば残っても誰にも当たらない。
        import tempfile as _tf
        _d = _tf.mkdtemp(prefix="ci_repro_nonet_")
        sc = os.path.join(_d, "sitecustomize.py")
        with open(sc, "w", encoding="utf-8") as f:
            f.write(BLOCK)
        env["PYTHONPATH"] = _d
    bad = []
    try:
        for c in cmds:
            if "--init" in str(c).split() and "UCHIDOKORO_DOCS" not in env:
                # ★本物の控えの置き場では、空の控えを作らせない★（2026-12-26・Codex review455）
                #   控えが消えているときに流すと、空の控えができて「消えた」ことが隠れる。
                #   在るときは何もしない命令なので、飛ばしても結果は同じ。
                print(f"  飛ばす {str(c)[:60]}  （本物の控えの置き場なので作りません）")
                continue
            args = argv_of(c)
            why = argv_problem(c, args)
            if why:
                print(f"  ★NG {str(c)[:66]}  ({why})")
                bad.append((c, "", "★" + why + "★"))
                continue
            try:
                r = subprocess.run([sys.executable] + args[1:], cwd=root, env=env,
                                   capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=_LIMIT)
                code, out, err = r.returncode, r.stdout or "", r.stderr or ""
            except subprocess.TimeoutExpired:
                code, out, err = 124, "", "★時間切れ（通信待ちの疑い）★"
            mark = "OK  " if code == 0 else "★NG"
            print(f"  {mark} {' '.join(args[1:])[:66]}  (exit {code})")
            if code != 0:
                bad.append((c, out[-800:], err[-400:]))
    finally:
        if sc:
            import shutil as _sh2
            _rmtree_hard(os.path.dirname(sc))
    return bad


# ★★自己試験の段だけを、写しを分けて同時に流す★★（2026-12-26）
#   ★なぜ要るか★＝土台のファイルを触った日は、壊し方の段が空から回って2時間級になり、
#   push の前に最後まで流し切れなかった（2026-12-25は41分で止めた）。
#   自己試験の段だけなら、1本ずつ流しても約14分。写しを分ければさらに短い。
#   ★同じフォルダの中で同時に流さない★＝試験どうしが同じ場所を奪い合って落ちる（罠㊷）。
#   だから仕事をする係ごとに、作業ツリーの写し・記録の置き場を別にする。
def split_setup(cmds: list) -> tuple:
    """★純関数★ (どの写しでも先に要る準備, 手分けしてよい試験)

    準備＝控えの初期化（--init）。CI では1台の機械で先に流れるので、写しを分けたら写しごとに要る。
    """
    setup = [c for c in cmds if "--init" in str(c).split()]
    return setup, [c for c in cmds if c not in setup]


def run_split(cmds: list, slots: list, run_cmds, slow=()) -> tuple:
    """試験を手の空いた係へ順に渡す → (落ちたもの, 1本ずつの秒数)

    run_cmds(コマンドの並び, 係) → 落ちたもの（_run と同じ形）
    ★1本でも流し漏れたら赤にする★（係が途中で倒れても、緑で終わらせない）。
    """
    setup, rest = split_setup(cmds)
    # ★時間のかかるものから渡す★（最後に残ると、それだけを待つことになる）
    queue = sorted(range(len(rest)), key=lambda i: (not any(x in rest[i] for x in slow), i))
    lock = threading.Lock()
    bad, took, done = [], [], set()

    def work(slot):
        try:
            b = run_cmds(setup, slot) if setup else []
            if b:
                with lock:
                    bad.extend(b)
                return                    # 準備ができない写しの結果は、証拠にならない
            while True:
                with lock:
                    if not queue:
                        return
                    i = queue.pop(0)
                t0 = time.time()
                b = run_cmds([rest[i]], slot)
                with lock:
                    done.add(i)
                    took.append((time.time() - t0, rest[i]))
                    bad.extend(b)
        except Exception as e:            # noqa: BLE001
            with lock:
                bad.append((f"係 {slot} が途中で止まりました", "", f"{type(e).__name__}: {e}"))

    ths = [threading.Thread(target=work, args=(x,)) for x in slots]
    for th in ths:
        th.start()
    for th in ths:
        th.join()
    missed = [rest[i] for i in range(len(rest)) if i not in done]
    bad += [(c, "", "★この試験は流れていません★") for c in missed]
    return bad, sorted(took, reverse=True)


def _work_copy(src: str, root: str) -> None:
    """作業ツリーの写しを作る（追跡ファイル＋まだ add していない新しいファイル＋.git）。

    ★本物の GitHub へは送れない写しにする★（mutation_check.block_real_push・できなければ例外）。
    """
    import mutation_check as _mc
    r = subprocess.run(["git", "-C", src, "ls-files", "-z", "-c", "-o", "--exclude-standard"],
                       capture_output=True)
    rels = sorted({x for x in r.stdout.decode("utf-8").split("\0") if x})
    if r.returncode != 0 or len(rels) < 100:
        raise RuntimeError(f"写しを作れません（git ls-files の結果が {len(rels)} 件）")
    for rel in rels:
        a, b = os.path.join(src, rel), os.path.join(root, rel)
        if os.path.isfile(a):             # index にあるが手元に無い（消した直後など）は飛ばす
            os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.copy2(a, b)
    shutil.copytree(os.path.join(src, ".git"), os.path.join(root, ".git"))
    _mc.block_real_push(root)


def selftests_only(cmds: list, src: str, no_net: bool, jobs: int) -> tuple:
    """自己試験の段だけを jobs 個の写しで同時に流す → (落ちたもの, 1本ずつの秒数)"""
    import mutation_check as _mc
    tmp = tempfile.mkdtemp(prefix="ci_self_")
    try:
        envs = {}

        def make(k):
            root = os.path.join(tmp, str(k), "repo")
            _work_copy(src, root)
            env = {"PYTHONDONTWRITEBYTECODE": "1", **_mc.no_push_git_env(os.environ)}
            for name, sub in (("UCHIDOKORO_LOGS", "logs"), ("UCHIDOKORO_RESEARCH", "research")):
                env[name] = os.path.join(tmp, str(k), sub)
                os.makedirs(env[name], exist_ok=True)
            if os.environ.get("UCHI_EMPTY_DOCS"):
                env["UCHIDOKORO_DOCS"] = os.path.join(tmp, str(k), "docs")
                os.makedirs(env["UCHIDOKORO_DOCS"], exist_ok=True)
            envs[k] = (root, env)

        ths = [threading.Thread(target=make, args=(k,)) for k in range(jobs)]
        for th in ths:
            th.start()
        for th in ths:
            th.join()
        if len(envs) != jobs:
            raise RuntimeError(f"写しが {len(envs)}/{jobs} 個しかできませんでした")
        return run_split(cmds, list(range(jobs)),
                         lambda cs, k: _run(cs, envs[k][0], no_net, envs[k][1]), _mc.SLOW)
    finally:
        _rmtree_hard(tmp)


def selftest() -> int:
    """★この道具自身の試験★（2026-08-31）。"""
    ok_all, ran = True, [0]

    def t(name, cond):
        nonlocal ok_all
        ran[0] += 1
        ok_all = ok_all and bool(cond)
        print(("✅" if cond else "❌") + " " + name)

    def _ok(c):
        return argv_problem(c, argv_of(c)) == ""

    t("★★リダイレクトと条件つなぎを引数にしない★★"
      "（毎回1本、嘘の赤が出ていた）",
      argv_of("python scripts/crosscheck_gates.py > cc.log 2>&1 || rc=1")
      == ["python", "scripts/crosscheck_gates.py"]
      and _ok("python scripts/crosscheck_gates.py > cc.log 2>&1 || rc=1"))
    t("　ふつうの引数はそのまま残す",
      argv_of("python scripts/x.py --check --slug abc")
      == ["python", "scripts/x.py", "--check", "--slug", "abc"])
    t("★★引用符を外して渡す★★（本物のワークフローの行・Codexの指摘）",
      argv_of('python scripts/check_duplicate.py '
              '--name "存在しない機種テスト用XYZ"')
      == ["python", "scripts/check_duplicate.py", "--name",
          "存在しない機種テスト用XYZ"])
    t("　引用符の中の空白は1つの引数のまま",
      argv_of('python a.py --name "あ い"')
      == ["python", "a.py", "--name", "あ い"])
    t("★★再現できない書き方は赤にする（黙って切らない）★★",
      not _ok("python a.py --fast | tail -n 5")
      and not _ok("python a.py < in.txt")
      and not _ok("cd x && python a.py")
      and not _ok("VAR=x python a.py")
      and not _ok("python a.py; python b.py"))
    t("　空白の無い記号でも赤にする（切れ目として現れない）",
      not _ok("python a.py|b") and not _ok("python a.py>log"))
    t("　置換・変数・行の継続も赤にする",
      not _ok("python a.py $(date)")
      and not _ok("python a.py ${X}")
      and not _ok("python a.py " + chr(92)))
    t("　追記のリダイレクトは通す",
      argv_of("python a.py >> log.txt") == ["python", "a.py"]
      and _ok("python a.py >> log.txt"))
    t("★★読み取れない行は黙って飛ばさない★★",
      argv_problem("> x", argv_of("> x")) != "")
    t("　python 以外の行も断る",
      argv_problem("bash a.sh", argv_of("bash a.sh")) != "")
    t("　まっとうな行は断らない",
      argv_problem("python a.py --x", argv_of("python a.py --x")) == "")
    # ★★本物のワークフローの全部の行が通ること★★
    #   （手作りの例だけで採点しない・罠①）
    _c1, _b1 = _commands("Self-tests")
    _c2, _b2 = _commands("Repository audits")
    _c3, _b3 = _commands(MUT_STEP)
    _lines = _c1 + _c2 + _c3
    _ng = [c for c in _lines if argv_problem(c, argv_of(c))]
    t(f"★★いまのワークフローの {len(_lines)} 行が全部読める★★",
      bool(_lines) and not _ng)
    t("★★いまのワークフローに、読み取れない呼び出しが無い★★",
      not (_b1 + _b2 + _b3))
    # ★★分担の工程（2026-11-07）★★
    import mutation_check as _mc
    _g, _gw = mutation_groups(_c3, _mc.SHARDS)
    t(f"★★いまのワークフローの分担の工程を {_mc.SHARDS} 台に分けて流せる★★",
      _gw == "" and _g == [("MUT_SHARD", str(k)) for k in range(1, _mc.SHARDS + 1)])
    def _mg_why(c):
        # ★例外で落ちたのを「止めた」と数えない★（罠⑤）
        try:
            return mutation_groups(c, 4)[1]
        except Exception:                 # noqa: BLE001
            return ""
    t("★分担つきの呼び出しが無い工程は止める（黙って飛ばさない）★",
      _mg_why(["python scripts/a.py --selftest"]) != "")
    t("★分担つきの呼び出しが2本ある工程も止める★",
      _mg_why(["python a.py --shard-env A", "python b.py --shard-env B"]) != "")
    # ★★前置きのある呼び出しを「読み飛ばさない」★★（Codexの3回目のP2）
    #   ★直す前は `python ` で始まる行だけを拾っていたので、
    #     この形は _parse に届きもせず、黙って検査を飛ばしていた★
    _fake = ["    - name: Self-tests",
             "      run: |",
             "        # python の話をしているだけのコメント",
             "        set -euo pipefail",
             "        python scripts/ok.py",
             "        PYTHONUTF8=1 python scripts/a.py",
             "        timeout 30 python scripts/b.py",
             "        cd sub && python scripts/c.py",
             "        /usr/bin/python scripts/d.py",
             "        ./venv/bin/python scripts/e.py",
             "    - name: 次"]
    _fc, _fb = _scan_block(_fake, "Self-tests")
    t("★★前置きのある python 呼び出しを見つける★★"
      "（読み飛ばすと、その検査を飛ばしたまま緑になる）",
      _fc == ["python scripts/ok.py"] and len(_fb) == 5)
    t("　コメントや入れ物の行は読み飛ばす",
      not any("set -euo" in x for x in _fb)
      and not any("コメント" in x for x in _fb))
    # ★★本物の控えの置き場では、控えの初期化を流さない★★（2026-12-26・Codex review455）
    _ran = []
    _keep_run, _keep_docs = subprocess.run, os.environ.pop("UCHIDOKORO_DOCS", None)
    _keep_empty = os.environ.pop("UCHI_EMPTY_DOCS", None)
    try:
        def _rec_run(args, **kw):
            _ran.append((args[1:], (kw.get("env") or {}).get("UCHIDOKORO_DOCS")))
            return subprocess.CompletedProcess(args, 0, "", "")
        subprocess.run = _rec_run
        _ini = ["python scripts/x.py --init --if-missing", "python scripts/x.py --selftest"]
        _run(_ini, BASE, False)
        _real = [a for a, _d in _ran]
        _ran.clear()
        _run(_ini, BASE, False, {"UCHIDOKORO_DOCS": "Z:/tmp_docs"})
        _tmpd = [a for a, _d in _ran]
    finally:
        subprocess.run = _keep_run
        for _k, _v in (("UCHIDOKORO_DOCS", _keep_docs), ("UCHI_EMPTY_DOCS", _keep_empty)):
            if _v is not None:
                os.environ[_k] = _v
    t("★★本物の控えの置き場では、空の控えを作る命令を流さない★★",
      _real == [["scripts/x.py", "--selftest"]])
    t("　一時の置き場では、今までどおり流す", len(_tmpd) == 2)
    # ★★自己試験の段だけを、写しを分けて流す★★（2026-12-26）
    _sc = ["python a.py --selftest", "python c.py --init --if-missing", "python slow.py --selftest",
           "python b.py --selftest"]
    _calls = []

    def _fake_run(cs, k):
        _calls.extend((c, k) for c in cs)
        if any("boom" in c for c in cs):
            raise RuntimeError("係が倒れた")
        return [(c, "", "赤") for c in cs if "red" in c]
    _bad, _took = run_split(_sc, [0, 1, 2], _fake_run, ("slow.py",))
    t("★★手分けしても、どの試験もちょうど1回ずつ流す★★",
      _bad == [] and sorted(c for c, _k in _calls if "--init" not in c) == sorted(x for x in _sc if "--init" not in x)
      and len(_took) == 3)
    t("★控えの初期化は、写しごとに必ず先に流す★",
      all([c for c, k in _calls if k == n][0].endswith("--init --if-missing") for n in (0, 1, 2)))
    _calls.clear()
    run_split(_sc, [0], _fake_run, ("slow.py",))
    t("　時間のかかる試験から先に渡す", _calls[1][0] == "python slow.py --selftest")
    t("★★落ちた試験は、手分けしても赤のまま返す★★",
      [x[0] for x in run_split(["python red.py", "python ok.py"], [0, 1], _fake_run)[0]] == ["python red.py"])
    _bm = run_split(["python boom.py", "python x.py", "python y.py"], [0], _fake_run)[0]
    t("★★係が途中で倒れたら、流れなかった試験を全部赤にする（緑で終わらせない）★★",
      {"python boom.py", "python x.py", "python y.py"} <= {x[0] for x in _bm})
    t("★準備に失敗した写しでは試験を流さず、流れなかった試験として赤にする★",
      "python x.py" in {x[0] for x in run_split(["python red.py --init", "python x.py"], [0], _fake_run)[0]})
    print(f"{ran[0]}/{ran[0]} 合格" if ok_all else "不合格あり")
    return 0 if ok_all else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="CIの検査を手元で再現する")
    ap.add_argument("--empty-docs", action="store_true",
                    help="★控えが1つも無い機械として流す★（CIと同じ条件）")
    ap.add_argument("--clone", action="store_true",
                    help="綺麗な写しを作って流す（★CIに最も近い★）")
    ap.add_argument("--audits", action="store_true",
                    help="Repository audits も流す")
    ap.add_argument("--with-net", action="store_true",
                    help="通信を断たない（ふだんは断つ）")
    ap.add_argument("--selftest", action="store_true",
                    help="この道具自身の試験")
    ap.add_argument("--selftests-only", action="store_true",
                    help="★自己試験の段だけ★を流す（壊し方の段は流さない）")
    ap.add_argument("--jobs", type=int, default=4,
                    help="--selftests-only のとき、写しをいくつ作って同時に流すか（1〜8）")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.selftests_only and a.audits:
        print("★--selftests-only と --audits は一緒に使えません★（監査は通しのほうで流してください）")
        return 2
    if not 1 <= a.jobs <= 8:
        print("★--jobs は 1〜8 です★")
        return 2
    if a.empty_docs:
        os.environ["UCHI_EMPTY_DOCS"] = "1"

    cmds, unread = _commands("Self-tests")
    mut_cmds, mut_unread = _commands(MUT_STEP)
    unread += mut_unread
    import mutation_check as _mc
    groups, gwhy = mutation_groups(mut_cmds, _mc.SHARDS)
    if gwhy:
        print(f"★{MUT_STEP} の工程を再現できません: {gwhy}★")
        return 2
    if a.audits:
        _c2, _b2 = _commands("Repository audits")
        cmds += _c2
        unread += _b2
    if not cmds:
        print("★ワークフローからコマンドを読めませんでした★")
        return 2
    if unread:
        # ★読めない行があるなら「全部通りました」と言わない★
        print(f"★python を動かしているのに読み取れない行が {len(unread)} 本あります★")
        for x in unread:
            print("   " + x[:90])
        print("  （この形はこの道具では再現できません。"
              "ワークフローの書き方を戻すか、この道具を直してください）")
        return 2
    if a.selftests_only:
        groups = []
    print(f"CIが流す検査: {len(cmds)} 本"
          + ("（★自己試験の段だけ★）" if a.selftests_only else "")
          + (f"＋分担の工程 {len(mut_cmds)} 本×{len(groups)} 台" if groups else "")
          + ("（通信あり）" if a.with_net else "（★通信なし★）"))

    root, tmp = BASE, None
    if a.clone:
        tmp = tempfile.mkdtemp(prefix="ci_repro_")
        root = os.path.join(tmp, "repo")
        print(f"綺麗な写しを作ります: {root}")
        r = subprocess.run(["git", "clone", "-q", BASE, root],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print("★写しを作れませんでした★")
            return 2
        # ★リモートは本物に合わせる★（clone すると写し元を指してしまい、
        #   push先を見る検査が本番と違う結果になる）
        url = subprocess.run(["git", "-C", BASE, "remote", "get-url", "origin"],
                             capture_output=True, text=True).stdout.strip()
        if url:
            subprocess.run(["git", "-C", root, "remote", "set-url", "origin", url],
                           capture_output=True)
    print()
    try:
        if a.selftests_only:
            _t0 = time.time()
            bad, took = selftests_only(cmds, root, not a.with_net, a.jobs)
            print(f"\nかかった時間: {time.time() - _t0:.0f}秒（写し {a.jobs} 個）／長いもの: "
                  + "・".join(f"{c.split()[1].split('/')[-1]} {n:.0f}秒" for n, c in took[:4]))
        else:
            bad = _run(cmds, root, not a.with_net)
        # ★CIと同じく、台ごとに別の機械として流す★（控えも台ごとに空から）
        for name, k in groups:
            print(f"--- {MUT_STEP}（{name}={k}）---")
            bad += _run(mut_cmds, root, not a.with_net, {name: k})
    finally:
        if tmp:
            _rmtree_hard(tmp)

    print()
    if not bad:
        if a.selftests_only:
            # ★流していない段があることを必ず言う★（「全部通った」と読ませない）
            print("★自己試験の段は全部通りました★（★壊し方の段と監査は流していません★）")
        else:
            print("★全部通りました（CIと同じ条件）★")
        # ★★同じ条件ではない部分を、毎回はっきり言う★★
        #   （2026-08-21・実際にこれで8コミットぶんCIが赤くなった）
        #   ★何が起きたか★＝「動いている処理の目印は奪えない」という試験を
        #   入れた。Windows では正しいが、★Linux では開いたままでも
        #   rename できるので成り立たない★。ci_repro は手元（Windows）で
        #   走るので、この差は絶対に出ない。
        #   ＝★「全部通りました」を「CIも通る」と読まないための注意書き★
        import platform as _pf
        if _pf.system() != "Linux":
            print()
            print("★ただしOSは同じではありません★"
                  f"（ここ={_pf.system()} ／ CI=Linux）")
            print("  ★OSで振る舞いが変わるもの★＝"
                  "開いたままのファイルを消す・名前を変える／"
                  "ファイル名の大文字小文字／改行／パスの区切り")
            print("  ★これらに依存する試験を書いたら、ここでは分かりません★"
                  "（2026-08-21に実際にCIが8コミットぶん赤くなりました）")
        return 0
    print(f"★落ちたもの: {len(bad)} 本★")
    for c, out, err in bad:
        print("=" * 60)
        print(c)
        print(out)
        if err.strip():
            print("--- stderr ---")
            print(err)
    return 1


if __name__ == "__main__":
    sys.exit(main())
