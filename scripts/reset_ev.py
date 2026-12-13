"""★朝一リセットのランキングを「リセット時お得な順」に並べるための控え★（2026-11-09・運営者の決定）

使い方:
  python scripts/reset_ev.py --next 5                 … 今日確かめる機種（1日5件・同じ日は同じ割り当て）
  python scripts/reset_ev.py --apply <決定ファイル> [--dry-run]   … 2AIの決定を書く（EV / NO_EV）
  python scripts/reset_ev.py --tried <slug> --result UNREADABLE|UNDECIDED|ERROR   … 試しただけ（記録は変えない）
  python scripts/reset_ev.py --check                  … 並び順・古さ・進み具合（番人・タスク）
  python scripts/reset_ev.py --image-list <ページURL>   … ページに載っている画像と alt（表が画像だけのとき）
  python scripts/reset_ev.py --image-get <ページURL> <画像URL> --slug X   … 2AIに見せる画像を1枚取る（ops/reset_ev_img）
  python scripts/reset_ev.py --image-clean [--slug X]   … 読み終えた画像を消す（書けたときは自動で消える）
  python scripts/reset_ev.py --selftest

★なぜ要るか★＝朝一リセットのランキングは「通常時とリセット後の狙い目の差」で並べていたが、
  読者が知りたいのは「リセットされた台はどれがお得か」（運営者・2026-11-09）。
  外のサイトが出している「リセット後0Gから打ったときの期待値（5.6枚交換）」を2AIが読み、その順に並べる。
★★金額はどこにも出さない★★（運営者「金額とかは載せない・並び替えるだけ」）
  控え（金額・引用）… Documents/uchidokoro/reset_ev.json（リポジトリの外）
  並び順（slugの列だけ）… assets/data/reset-ev-order.json（リポジトリの中・ページが読む）
  ★ページの生成とCIは並び順だけを読む★（控えはCIに無い＝罠㊱）。控えとの一致は --check（このPCだけ）。
★マイナスの機種も並べる★（運営者の決定）。プラス・マイナスは読者に言わない。
★決めるのは2AI／機械が見るのは形と実在だけ★（鉄則0z）
  ・判断者の組と理由15字以上
  ・URLが通信してよい名簿の先（用途 reset_ev）で、取り直した本文に4つの逐語引用がそのまま在る
  ・表題の引用に「リセット」か「設定変更」、見出しの引用に「5.6」か「56」
  ・★0Gの行の引用に、符号つきの金額がそのまま在る★（-2186 なら「-2,186円」等。プラスなら直前にマイナス記号が無い）
  ・どの表・どの列を採るか（リセット後の表か・現金投資か・CZ間かAT間か）は2AIが原文で決めて why に書く
★サイトの優先順位は固定★＝なな徹 → スロパチクエスト → パチ7（上に値があれば下は見ない・大きい値を選ばない）。
★失敗は記録を書き換えない★（tries に残すだけ）。試した日と確かめた日（checked）は別。
"""
import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import local_paths as _lp  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORDER = os.path.join(BASE, "assets", "data", "reset-ev-order.json")
STORE = _lp.doc("reset_ev.json")
ORDER_SCHEMA = "reset-ev-order/v1"
STORE_SCHEMA = "reset-ev/v1"
PURPOSE = "reset_ev"
# ★サイトの優先順位（固定）★＝発行者の鍵 → ホスト
#   ★パチ7は機種ページに期待値を載せていない（2026-11-09確認）ので入れていない★＝通信の名簿でも
#   用途 reset_ev を許していない。載るようになったら、規約の記録に書いてから名簿とここの両方に足す。
SITES = {
    "nana-press": ("nana-press.com", "www.nana-press.com"),
    "slopachi-quest": ("slopachi-quest.com", "www.slopachi-quest.com"),
}
SITE_ORDER = ("nana-press", "slopachi-quest")
QUOTE_KEYS = ("title", "header", "row", "conditions")
# ★★表の題にリセットの語が無い「天井短縮時」の表（2026-11-27）★★＝なな徹は、設定変更でも
#   ほかの契機（ST駆け抜け等）でも短縮される機種で、表を「天井短縮あり時の天井期待値」とだけ題する。
#   そのときだけ、設定変更（リセット）で天井が短縮されるという同じページの逐語を5つ目の引用に要る。
#   ★どちらの表を採るかは2AIが原文で決めて why に書く★（機械は語と実在だけ見る）。
#   直す前は題だけで断り、パリピ孔明・ゴッドイーター・七つの魔剣が2週間決まらないままだった。
SHORT_KEY = "shortening"
# ★★表が画像だけのとき（2026-12-13・運営者「画像でも読める方が良い」「2AIでのチェックに」）★★
#   画像の中の文字は機械が照合できないので、★2AIが別々に画像を読み、読みが一字一句一致したとき★だけ受け取る。
#   機械が見るのは＝画像が取り直したページに img / source として載っている・alt が一致・画像を取り直して
#   指紋が2AIの読んだものと同じ・読みが2人で一致・題（か alt）にリセット・見出しに5.6・セルに符号つきの金額。
#   ★文字で書いてある部分（算出条件）は今までどおり取り直して照合する★。★画像は控えない（指紋だけ）★。
IMAGE_PURPOSE = "reset_ev_image"
IMAGE_QUOTE_KEYS = ("conditions",)
IMAGE_KEYS = ("url", "sha256", "alt", "reads")
READ_KEYS = ("title", "header", "row", "cell")
MAX_READ = 120
IMAGE_DIR = _lp.doc("ops", "reset_ev_img")
_SHA = re.compile(r"^sha256:[0-9a-f]{64}$")
_IMG_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
COND_KEYS = ("rate", "money", "setting", "stop", "not_included")
TRY_RESULTS = ("UNREADABLE", "UNDECIDED", "ERROR")
MIN_WHY = 15
MIN_QUOTE, MAX_QUOTE = 8, 200
PER_DAY = 5
RETRY_DAYS = 2
STALE_DAYS = 60          # 確かめ直していない記録の古さの線（暫定版の表が更新されるため）
STALL_DAYS = 3           # これだけ1件も確かめ終えなければ知らせる
_SLUG = re.compile(r"^[a-z0-9_]+$")
_MINUS = "-−▲"
JST = _dt.timezone(_dt.timedelta(hours=9))


class EvError(Exception):
    pass


def _today() -> str:
    return _dt.datetime.now(JST).strftime("%Y-%m-%d")


# ---------------------------------------------------------------- 公開の並び順（リポジトリの中）

def read_order(path: str = "") -> list:
    """★無ければ空・形が違えば例外★（黙って0件と読まない）"""
    path = path or ORDER
    if not os.path.isfile(path):
        return []
    import safe_json as _sj
    d = _sj.read_json(path, expect=dict)
    if d.get("schema") != ORDER_SCHEMA or not isinstance(d.get("order"), list):
        raise EvError("reset-ev-order.json の形が違います")
    order = d["order"]
    if any(not isinstance(s, str) or not _SLUG.match(s) for s in order):
        raise EvError("reset-ev-order.json に slug の形でないものがあります")
    if len(set(order)) != len(order):
        raise EvError("reset-ev-order.json に同じ機種が2回あります")
    return list(order)


def order_from(store: dict) -> list:
    """★控えから並び順を作る唯一の場所★＝EV の記録を金額の大きい順・同額は slug 順"""
    recs = [(s, r) for s, r in (store.get("records") or {}).items()
            if isinstance(r, dict) and r.get("state") == "EV"]
    recs.sort(key=lambda x: (-int(x[1]["ev_yen"]), x[0]))
    return [s for s, _ in recs]


def _order_bytes(order: list) -> bytes:
    return (json.dumps({"schema": ORDER_SCHEMA, "order": order}, ensure_ascii=False, indent=1)
            + "\n").encode("utf-8")


# ---------------------------------------------------------------- 控え（リポジトリの外）

def empty_store() -> dict:
    return {"schema": STORE_SCHEMA, "records": {}, "tries": {}, "plan": {}}


def read_store(path: str = "", order_path: str = "") -> dict:
    """★無ければ空＝ただし公開の並び順が既にあるときは止める★（Codex impl の1）＝
    控えが消えたのを最初の日と取り違えると、公開中の並び順を空や1件で上書きしてしまう。
    ★戻し方はバックアップから控えを戻すこと★（作り直さない）"""
    path = path or STORE
    if not os.path.isfile(path):
        if read_order(order_path):
            raise EvError("控え（reset_ev.json）が無いのに、公開の並び順があります"
                          "／★控えをバックアップから戻してください（作り直しません）★")
        return empty_store()
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or d.get("schema") != STORE_SCHEMA:
        raise EvError("reset_ev.json の形が違います")
    for k in ("records", "tries", "plan"):
        if not isinstance(d.get(k), dict):
            raise EvError(f"reset_ev.json の {k} の形が違います")
    if "started" in d:
        try:
            _dt.date.fromisoformat(str(d["started"]))
        except ValueError:
            raise EvError("reset_ev.json の started（始めた日）が日付ではありません")
    for slug, rec in d["records"].items():
        bad = record_problems(slug, rec)
        if bad:
            raise EvError(f"reset_ev.json の {slug} の記録が決まりに合いません: {bad[0]}")
    return d


def _store_bytes(store: dict) -> bytes:
    return (json.dumps(store, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")


def _replace_bytes(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _write_both(store: dict, store_path: str, order_path: str) -> None:
    """★控えと並び順を一緒に書く（全か無か）★＝片方が書けなければ、書いた方を元へ戻す"""
    new_s, new_o = _store_bytes(store), _order_bytes(order_from(store))
    old_s = open(store_path, "rb").read() if os.path.isfile(store_path) else None
    old_o = open(order_path, "rb").read() if os.path.isfile(order_path) else None
    _replace_bytes(store_path, new_s)
    try:
        if old_o != new_o:
            _replace_bytes(order_path, new_o)
    except Exception:
        if old_s is None:
            os.remove(store_path)
        else:
            _replace_bytes(store_path, old_s)
        raise


# ---------------------------------------------------------------- 記録・決定の検査（純関数）

def _judges(by) -> frozenset:
    if isinstance(by, str):
        return frozenset(x.strip() for x in by.split(",") if x.strip())
    return frozenset(str(x).strip() for x in (by or []))


def _site_of(url: str) -> str:
    import urllib.parse as _up
    try:
        p = _up.urlsplit(str(url or ""))
    except ValueError:
        return ""
    if p.scheme != "https":
        return ""
    host = (p.hostname or "").lower()
    for key, hosts in SITES.items():
        if host in hosts:
            return key
    return ""


def flat(s) -> str:
    """★比べる形★＝NFKC でそろえ、空白を全部詰める（表のセルの区切りに左右されない）"""
    return "".join(unicodedata.normalize("NFKC", str(s or "")).split())


def signed_amount_in(ev: int, quote: str) -> bool:
    """★符号つきの金額がそのまま引用にあるか★（桁区切りは外す・単位「円」まで）"""
    # ★空白は詰めずに1つへそろえる★＝表のセルの区切りを消すと「150 316円」が「150316円」になる
    t = " ".join(unicodedata.normalize("NFKC", str(quote or "")).split())
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)
    n = str(abs(int(ev)))
    if ev < 0:
        return re.search(r"[%s] ?%s円" % (re.escape(_MINUS), n), t) is not None
    for m in re.finditer(r"(?<![\d.])\+?%s円" % n, t):
        before = t[:m.start()].rstrip()
        if not before or before[-1] not in _MINUS + "△":
            return True
    return False


def record_problems(slug: str, rec) -> list:
    """★控えに入っている記録の形★（読むたびに同じ検査をする）"""
    import confirmed_values as _cv
    if not _SLUG.match(str(slug)):
        return ["slug の形が違います"]
    if not isinstance(rec, dict):
        return ["記録が辞書ではありません"]
    out = []
    if _judges(rec.get("by")) not in _cv.JUDGE_PAIRS:
        out.append(f"判断者は {_cv.JUDGES_LABEL} です")
    if len(str(rec.get("why") or "").strip()) < MIN_WHY:
        out.append(f"理由（why）は{MIN_WHY}字以上です")
    try:
        _dt.date.fromisoformat(str(rec.get("checked") or ""))
    except ValueError:
        out.append("確かめた日（checked）が日付ではありません")
    st = rec.get("state")
    if st == "EV":
        ev = rec.get("ev_yen")
        if type(ev) is not int:
            out.append("金額（ev_yen）が整数ではありません")
        if rec.get("site") not in SITES or _site_of(rec.get("url")) != rec.get("site"):
            out.append("出典のURLとサイトが合いません")
        q = rec.get("quotes")
        img = rec.get("image")
        if "image" in rec:          # ★有無は鍵で決める★（null も画像の道として検査し、文字の道へ落とさない）
            if not isinstance(q, dict) or set(q) - {SHORT_KEY} != set(IMAGE_QUOTE_KEYS):
                out.append("画像の表のときの引用（quotes）は conditions だけ（と、短縮の表なら shortening）です")
            else:
                for k in q:
                    v = q.get(k)
                    if not isinstance(v, str) or not (MIN_QUOTE <= len(v.strip()) <= MAX_QUOTE):
                        out.append(f"引用 {k} は{MIN_QUOTE}〜{MAX_QUOTE}字です")
            if not out:
                out += image_problems(img, rec, q)
        elif not isinstance(q, dict) or set(q) - {SHORT_KEY} != set(QUOTE_KEYS):
            out.append("引用（quotes）は title・header・row・conditions の4つ（と、短縮の表なら shortening）です")
        else:
            for k in q:
                v = q.get(k)
                if not isinstance(v, str) or not (MIN_QUOTE <= len(v.strip()) <= MAX_QUOTE):
                    out.append(f"引用 {k} は{MIN_QUOTE}〜{MAX_QUOTE}字です")
            if not out:
                if not any(w in flat(q["title"]) for w in ("リセット", "設定変更")):
                    sh = flat(q.get(SHORT_KEY) or "")
                    if not (any(w in sh for w in ("リセット", "設定変更")) and "短縮" in sh):
                        out.append("表題の引用に「リセット」か「設定変更」がありません"
                                   "（天井短縮時の表なら、設定変更で天井が短縮されるという逐語を shortening に）")
                if not any(w in flat(q["header"]) for w in ("5.6", "56")):
                    out.append("見出しの引用に「5.6」か「56」がありません")
                if type(ev) is int and not signed_amount_in(ev, q["row"]):
                    out.append("0Gの行の引用に、符号つきの金額がそのままありません")
        c = rec.get("conditions")
        if not isinstance(c, dict) or set(c) != set(COND_KEYS) or \
                any(not isinstance(c[k], str) or not c[k].strip() for k in COND_KEYS):
            out.append("条件（conditions）は rate・money・setting・stop・not_included の5つ（空でない文）です")
        elif "5.6" not in flat(c["rate"]) and "56" not in flat(c["rate"]):
            out.append("条件の交換率が5.6枚ではありません")
    elif st == "NO_EV":
        s = rec.get("searched")
        if not isinstance(s, list) or not s or \
                any(not isinstance(x, str) or not _site_of(x) for x in s):
            out.append("NO_EV は見た先のURL（searched・名簿の3サイト）が1件以上要ります")
        # ★いちばん上のサイト（なな徹）を読まずに「値が無い」とは言えない★（Codex design2 の3）＝
        #   読めなかった・表の意味を決められなかったときは NO_EV ではなく --tried UNREADABLE / UNDECIDED
        elif not any(_site_of(x) == SITE_ORDER[0] for x in s):
            out.append("NO_EV は、いちばん上のサイト（なな徹）の機種ページを見た記録が要ります")
    else:
        out.append("state は EV / NO_EV のどちらかです")
    return out


_RATE56 = re.compile(r"(?<![\d.])(?:5\.6|56)枚")
_CELL = re.compile(r"^([-▲+]?)(\d{1,3}(?:,\d{3})+|\d+)円$")


def cell_amount(cell: str):
    """★画像のセルの読みを、符号つきの金額1つとして読む★（読めなければ None）
    セル全体が「符号・数字（桁区切り可）・円」だけのときだけ（NFKC でそろえ、全角のマイナスは - に）"""
    # ★空白は前後だけ落とす★（flat で全部詰めると「-40 17円」が -4017 になる）
    t = unicodedata.normalize("NFKC", str(cell or "")).strip().replace("−", "-")
    m = _CELL.match(t)
    if not m:
        return None
    n = int(m.group(2).replace(",", ""))
    return -n if m.group(1) in ("-", "▲") else n


def _has_reset_word(s: str) -> bool:
    return any(w in flat(s) for w in ("リセット", "設定変更"))


def _shortening_ok(q: dict) -> bool:
    sh = flat((q or {}).get(SHORT_KEY) or "")
    return _has_reset_word(sh) and "短縮" in sh


def image_problems(img, rec: dict, q: dict) -> list:
    """★画像の表の記録の形★（純関数・読むたびに同じ検査）＝2AIの読みが一致しているかと、言うだけでは通らない形"""
    if not isinstance(img, dict) or set(img) != set(IMAGE_KEYS):
        return ["image は url・sha256・alt・reads の4つです"]
    out = []
    if _site_of(img.get("url")) != rec.get("site") or not rec.get("site"):
        out.append("画像のURLが https でないか、ページと同じサイトではありません")
    if not isinstance(img.get("sha256"), str) or not _SHA.match(img["sha256"]):
        out.append("画像の指紋（sha256）の形が違います（sha256:＋64字）")
    alt = img.get("alt")
    if not isinstance(alt, str) or not (MIN_QUOTE <= len(alt.strip()) <= MAX_QUOTE):
        out.append(f"画像の alt は{MIN_QUOTE}〜{MAX_QUOTE}字です")
    reads = img.get("reads")
    judges = _judges(rec.get("by"))
    if not isinstance(reads, dict) or set(reads) != set(judges) or len(reads) < 2:
        return out + ["画像の読み（reads）は、判断者（by）の2人それぞれの読みです"]
    for who, r in reads.items():
        if not isinstance(r, dict) or set(r) != set(READ_KEYS) or any(
                not isinstance(r[k], str) or not (1 <= len(r[k].strip()) <= MAX_READ) for k in READ_KEYS):
            out.append(f"{who} の読みは title・header・row・cell の4つ（各1〜{MAX_READ}字）です")
    if out:
        return out
    # ★2人の読みが一字一句そろっていること★（NFKC・空白詰めで比べる）
    if len({tuple(flat(r[k]) for k in READ_KEYS) for r in reads.values()}) != 1:
        return ["2人の画像の読みが一致していません（題・見出し・行・セルのどれか）"]
    # ★題・見出し・セルは、読み手ごとに全員の読みを確かめる★（1人目だけを見ると、読み手の並び順で結果が変わる・review417）
    rs = list(reads.values())
    if not (all(_has_reset_word(x["title"]) for x in rs) or _has_reset_word(alt) or _shortening_ok(q)):
        out.append("画像の題の読みにも alt にも「リセット」か「設定変更」がありません"
                   "（天井短縮時の表なら、設定変更で天井が短縮されるという逐語を shortening に）")
    # ★空白は詰めない★（「5 6枚」を 56枚 に、「設定1 5.6枚」を 設定15.6枚 にしない・review416 の3）
    if not all(_RATE56.search(unicodedata.normalize("NFKC", x["header"])) for x in rs):
        out.append("画像の見出しの読みに「5.6枚」か「56枚」がありません（15.6・156・56G などは別の数）")
    ev = rec.get("ev_yen")
    # ★セルは読み手ごとに読む★（空白を詰めた比べ方では「-40 17円」と「-4017円」が一致してしまう・review415 の1）
    if type(ev) is int and any(cell_amount(x["cell"]) != ev for x in rs):
        out.append("画像のセルの読みが、符号つきの金額1つ（例「-4,017円」）として決定の金額と一致しません")
    return out


def srcset_urls(srcset: str) -> list:
    """★srcset の候補URL★（HTML の決まりどおり＝URLは空白までの続き。URLの中の「,」で切らない・review415 の3）"""
    out, s, i = [], str(srcset or ""), 0
    while i < len(s):
        while i < len(s) and (s[i].isspace() or s[i] == ","):
            i += 1
        j = i
        while j < len(s) and not s[j].isspace():
            j += 1
        url = s[i:j]
        i = j
        if url.endswith(","):
            url = url.rstrip(",")
        else:
            depth = 0                    # 説明（500w など）を次の「,」まで読み飛ばす（括弧の中の , は区切りでない）
            while i < len(s) and not (s[i] == "," and depth == 0):
                depth += {"(": 1, ")": -1}.get(s[i], 0)
                i += 1
        if url:
            out.append(url)
    return out


def page_images(html: str, base: str = "") -> dict:
    """★ページに載っている画像のURL → その画像の alt★
    数えるのは img の src・srcset と、★picture の中で★その img より前にある source の srcset だけ
    （video・audio の source、template・noscript の中は数えない）。
    ★同じURLに違う alt が付いていたら、そのURLは None★（どの画像要素か決められない＝受け取らない）"""
    import html.parser as _hp
    import urllib.parse as _up

    found = {}

    def put(u, alt):
        if u in found and found[u] is not None and flat(found[u]) != flat(alt):
            found[u] = None
        else:
            found.setdefault(u, alt)

    class P(_hp.HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.pending = []          # picture の中で img より前に出た source の URL
            self.in_picture = 0
            self.skip = 0              # template・noscript の中

        def _urls(self, a, with_src=True):
            out = []
            if with_src and a.get("src"):
                out.append(a["src"])
            out += srcset_urls(a.get("srcset") or "")
            return [_up.urljoin(base, u.strip()) for u in out if u.strip()]

        def handle_starttag(self, tag, attrs):
            a = {k: (v or "") for k, v in attrs}
            if tag in ("template", "noscript"):
                self.skip += 1
            if self.skip:
                return
            if tag == "picture":
                self.in_picture += 1
                self.pending = []
            elif tag == "source" and self.in_picture:
                self.pending += self._urls(a, with_src=False)      # ★source は srcset だけ★（src は画像の候補にならない）
            elif tag == "img":
                alt = a.get("alt", "")
                for u in self.pending + self._urls(a):      # pending は picture の中の source だけ
                    put(u, alt)
                self.pending = []

        def handle_endtag(self, tag):
            if tag in ("template", "noscript") and self.skip:
                self.skip -= 1
            elif tag == "picture" and not self.skip:
                self.in_picture = max(0, self.in_picture - 1)
                self.pending = []

    P().feed(html or "")
    return found


def _fetch_image(url: str) -> tuple:
    import new_machine_watch as _w
    with _w.fetching(IMAGE_PURPOSE):
        return _w._get_image(url)


_FINAL = {}      # 取ったページの URL → 転送後の最終URL（相対URLの画像を最終URLで解決するため・review416 の2）


def _default_fetch(u: str) -> str:
    import fetched_page as _fp
    pg = _fp.fetch(u, PURPOSE)
    _FINAL[u] = pg.final_url or u
    return pg.cleaned_html


def _base(page_url: str) -> str:
    return _FINAL.get(page_url) or page_url


def check_image(img: dict, site: str, html: str, page_url: str, image_fetch=None) -> None:
    """★画像の道で、言うだけでは通らないもの★（通らなければ EvError）
    ①画像が取り直したページにそのまま載っている ②alt が一致 ③画像を取り直して指紋が同じ（2AIが読んだもの）"""
    imgs = page_images(html, _base(page_url))
    if img["url"] not in imgs:
        raise EvError("その画像は、取り直したページに載っていません（img / source の src・srcset）")
    if imgs[img["url"]] is None:
        raise EvError("その画像のURLに、ページの中で違う alt が付いています（どの画像か決められません）")
    if flat(imgs[img["url"]]) != flat(img["alt"]):
        raise EvError("画像の alt が、取り直したページの alt と違います")
    try:
        body, final, _ct = (image_fetch or _fetch_image)(img["url"])
    except Exception as e:                       # noqa: BLE001
        raise EvError(f"画像を取り直せません: {type(e).__name__}: {str(e)[:120]}")
    if _site_of(final) != site:
        raise EvError("画像の到達先が、ページと同じサイトではありません")
    if "sha256:" + hashlib.sha256(body).hexdigest() != img["sha256"]:
        raise EvError("画像が、2AIが読んだものと違います（画像が差し替わった・別の大きさの画像）／読み直してください")


def image_get(page_url: str, image_url: str, slug: str, fetch=None, image_fetch=None,
              out_dir: str = "") -> dict:
    """★2AIに見せる画像を1枚取る★＝取り直したページに載っている画像だけ。置き場は ops/reset_ev_img（読んだら消す）"""
    if not _SLUG.match(str(slug or "")):
        raise EvError("slug の形が違います")
    site = _site_of(page_url)
    if not site:
        raise EvError("ページのURLが名簿のサイト（https）ではありません")
    if _site_of(image_url) != site:
        raise EvError("画像のURLがページと同じサイトではありません")
    try:
        html = (fetch or _default_fetch)(page_url)
    except Exception as e:                       # noqa: BLE001
        raise EvError(f"ページを取れません: {type(e).__name__}: {str(e)[:120]}")
    imgs = page_images(html, _base(page_url))
    if image_url not in imgs:
        raise EvError("その画像は、ページに載っていません（--image-list で載っている画像を見てください）")
    if imgs[image_url] is None:
        raise EvError("その画像のURLに、ページの中で違う alt が付いています（どの画像か決められません）")
    try:
        body, final, ctype = (image_fetch or _fetch_image)(image_url)
    except Exception as e:                       # noqa: BLE001
        raise EvError(f"画像を取れません: {type(e).__name__}: {str(e)[:120]}")
    if _site_of(final) != site:
        raise EvError("画像の到達先が、ページと同じサイトではありません")
    sha = "sha256:" + hashlib.sha256(body).hexdigest()
    out_dir = out_dir or IMAGE_DIR
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{slug}_{sha[7:15]}.{_IMG_EXT.get(ctype, 'img')}")
    with open(path, "wb") as f:
        f.write(body)
    return {"path": path, "sha256": sha, "alt": imgs[image_url], "url": image_url}


def image_clean(slug: str = "", out_dir: str = "") -> int:
    """★読み終えた画像を消す★（slug を渡せばその機種の分だけ）。消した数を返す"""
    out_dir = out_dir or IMAGE_DIR
    if not os.path.isdir(out_dir):
        return 0
    n = 0
    for name in os.listdir(out_dir):
        p = os.path.join(out_dir, name)
        if not os.path.isfile(p) or not re.match(r"^[a-z0-9_]+_[0-9a-f]{8}\.[a-z]+$", name) or (
                slug and not re.match(r"^%s_[0-9a-f]{8}\.[a-z]+$" % re.escape(slug), name)):
            continue
        os.remove(p)
        n += 1
    return n


def targets(rows=None) -> list:
    """★いまの朝一リセットの表の機種（slug・表の順＝狙える幅の大きい順）★"""
    import build_hub_pages as _bh
    if rows is None:
        rows = _bh.load_rows()
    return [r["slug"] for r in _bh.dataset_C(_bh.ranking_pool(rows))]


def build_record(dec: dict, fetch=None, today: str = "", image_fetch=None) -> dict:
    """★決定ファイルから記録を作る★（通らなければ EvError）。fetch・image_fetch は試験で差し替える"""
    rec = {k: dec.get(k) for k in ("state", "by", "why")}
    rec["by"] = ",".join(sorted(_judges(dec.get("by"))))
    rec["why"] = str(dec.get("why") or "").strip()[:600]
    rec["checked"] = today or _today()
    if dec.get("state") == "NO_EV":
        rec["searched"] = dec.get("searched")
        return rec
    rec.update({k: dec.get(k) for k in ("ev_yen", "site", "url", "quotes", "conditions")})
    if "image" in dec:
        rec["image"] = dec.get("image")
    bad = record_problems(str(dec.get("slug") or ""), rec)
    if bad:
        raise EvError(bad[0])
    if fetch is None:
        fetch = _default_fetch
    import confirmed_values as _cv
    try:
        html = fetch(rec["url"])
    except Exception as e:                       # noqa: BLE001
        raise EvError(f"出典を取り直せません: {type(e).__name__}: {str(e)[:120]}")
    body = flat(_cv.page_text(html, rec["url"]))
    for k in rec["quotes"]:
        if flat(rec["quotes"][k]) not in body:
            raise EvError(f"引用 {k} が、取り直した本文にそのままありません")
    if "image" in rec:
        check_image(rec["image"], rec["site"], html, rec["url"], image_fetch=image_fetch)
    rec["page_sha256"] = "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()
    return rec


def decision_problems(dec, target_slugs: list, machine_slugs: set) -> list:
    if not isinstance(dec, dict):
        return ["決定ファイルが辞書ではありません"]
    slug = str(dec.get("slug") or "")
    if not _SLUG.match(slug):
        return ["slug の形が違います（英小文字・数字・下線だけ）"]
    if dec.get("state") == "EV" and slug not in target_slugs:
        return [f"{slug} はいまの朝一リセットの表にありません"]
    if dec.get("state") == "NO_EV" and slug not in machine_slugs:
        return [f"{slug} は機種一覧にありません"]
    rec = dict(dec)
    rec.setdefault("checked", _today())
    rec["by"] = ",".join(sorted(_judges(dec.get("by"))))
    return record_problems(slug, {k: v for k, v in rec.items() if k != "slug"})


# ---------------------------------------------------------------- 書く

def apply(dec_path: str, dry_run: bool = False, store_path: str = "", order_path: str = "",
          fetch=None, rows=None, today: str = "", image_fetch=None, image_dir: str = "") -> int:
    """0＝並び順は変わらない／10＝並び順が変わった（ページを作り直してコミットする）／1＝断った／2＝控えが読めない"""
    import ranking_note as _rn
    import safe_json as _sj
    store_path, order_path = store_path or STORE, order_path or ORDER
    bad_code = _rn.unattended_code_problem()
    if bad_code:
        print(f"★書きません★ {bad_code}")
        return 1
    with open(dec_path, encoding="utf-8") as f:
        dec = json.load(f)
    try:
        store = read_store(store_path, order_path)
        before_order = read_order(order_path)
    except Exception as e:                       # noqa: BLE001
        print(f"★控えを読めません（書きません）: {type(e).__name__}: {e}★")
        return 2
    if rows is None:
        import build_hub_pages as _bh
        rows = _bh.load_rows()
    tg = targets(rows)
    ms = {m["slug"] for m in _sj.read_rows(os.path.join(BASE, "assets", "data", "machines.json"))}
    bad = decision_problems(dec, tg, ms)
    if bad:
        print("★書きません★")
        for b in bad:
            print("  - " + b)
        return 1
    slug = dec["slug"]
    try:
        rec = build_record(dec, fetch=fetch, today=today, image_fetch=image_fetch)
    except EvError as e:
        print(f"★書きません★ {e}")
        return 1
    new = json.loads(json.dumps(store))
    new["records"][slug] = rec
    new["tries"][slug] = {"date": today or _today(), "result": rec["state"]}
    new.setdefault("started", today or _today())
    after_order = order_from(new)
    if dry_run:
        print(f"{slug}: {rec['state']} を書けます（並び順は" +
              ("変わりません" if after_order == before_order else "変わります") + "）")
        return 0
    _write_both(new, store_path, order_path)
    if read_order(order_path) != after_order or read_store(store_path)["records"].get(slug) != rec:
        print("★書いた後の読み直しが合いません★")
        return 1
    if "image" in rec:
        # ★読み終えた画像は控えない★（指紋だけ記録に残す）
        try:
            image_clean(slug, image_dir)
        except OSError as e:
            # ★消せなくても書けた結果は変えない★（終了コード10が届かないと公開が止まる）＝次の --image-clean で消す
            print(f"（読み終えた画像を消せませんでした・あとで --image-clean: {type(e).__name__}）")
    # ★金額は出さない★（CIのログ・メールに載りうる）
    if after_order == before_order:
        print(f"{slug}: {rec['state']} を記録しました（並び順は変わりません・コミット不要）")
        return 0
    print(f"{slug}: {rec['state']} を記録し、並び順を作り直しました"
          f"（{before_order.index(slug) + 1 if slug in before_order else '-'}位 → "
          f"{after_order.index(slug) + 1 if slug in after_order else '-'}位）")
    return CHANGED


CHANGED = 10


def tried(slug: str, result: str, store_path: str = "", today: str = "", order_path: str = "") -> dict:
    """★試しただけ★（記録は変えない・並び順も変えない）"""
    if not _SLUG.match(str(slug)) or result not in TRY_RESULTS:
        raise EvError(f"slug と結果（{' / '.join(TRY_RESULTS)}）を確かめてください")
    store_path = store_path or STORE
    store = read_store(store_path, order_path)
    _prev = store["tries"].get(slug) or {}
    # ★続けてやり切れなかった回数★（pick が翌日に1回だけ先頭でやり直すのに使う・2026-11-25）
    _fails = (int(_prev.get("fails") or 1) + 1) if _prev.get("result") in TRY_RESULTS else 1
    store["tries"][slug] = {"date": today or _today(), "result": result, "fails": _fails}
    # ★始めた日★（Codex impl の3）＝一度も成功しないまま止まっていても、ここから日数を数えて知らせる
    store.setdefault("started", today or _today())
    _replace_bytes(store_path, _store_bytes(store))
    return store["tries"][slug]


# ---------------------------------------------------------------- 割り当て（ranking_queue とは別の枠）

def pick(n: int, items: list, store: dict, today: str) -> list:
    """まだ試していない機種（表の順）→ 確かめた日が古い順。今日試した・失敗して2日たっていないものは外す"""
    t = _dt.date.fromisoformat(today)

    def again(s):
        """★前の回にはじめてやり切れなかった機種★（翌日に先頭で1回やり直す・2026-11-25・運営者
        「見送られたことは次優先的に処理」）。回数の無い古い記録は今までどおり（先頭には出さない）"""
        tr = (store.get("tries") or {}).get(s) or {}
        return (tr.get("result") in TRY_RESULTS and tr.get("fails") == 1
                and _dt.date.fromisoformat(tr["date"]) < t)

    def usable(s):
        tr = (store.get("tries") or {}).get(s)
        if not tr:
            return True
        d = _dt.date.fromisoformat(tr["date"])
        if d >= t:
            return False
        if tr.get("result") in TRY_RESULTS and (t - d).days < RETRY_DAYS:
            return False
        return True
    tries = store.get("tries") or {}
    recs = store.get("records") or {}
    first = [s for s in items if again(s)]
    first.sort(key=lambda s: (tries[s]["date"], items.index(s)))
    fresh = [s for s in items if s not in tries and usable(s)]
    # ★失敗のやり直しと、確かめ終えた機種の取り直しは1件ずつ交互★（Codex design2 の2）＝
    #   どちらかを先にすると、もう片方に枠が回らなくなる
    failed = [s for s in items if s in tries and usable(s) and tries[s].get("result") in TRY_RESULTS
              and s not in first]
    failed.sort(key=lambda s: (tries[s]["date"], items.index(s)))
    redo = [s for s in items if s in tries and usable(s) and s not in failed and s not in first]
    redo.sort(key=lambda s: ((recs.get(s) or {}).get("checked") or "0000-00-00", items.index(s)))
    mixed = []
    for i in range(max(len(failed), len(redo))):
        mixed += failed[i:i + 1] + redo[i:i + 1]
    return (first + fresh + mixed)[:max(0, n)]


def plan_today(n: int, items: list, store: dict, today: str) -> list:
    """★その日の割り当ては最初の --next で決めて控え、同じ日は使い回す★（今日試した数は差し引く）"""
    p = store.get("plan") or {}
    if p.get("date") == today and isinstance(p.get("slugs"), list):
        chosen = p["slugs"]
    else:
        # ★★前の日の割り当てで手を付けられなかった機種は、今日の先頭に引き継ぐ★★（2026-11-25・Codexの4回目の指摘＝
        #   日が変わると選び直していたので、締切で残った機種が落ちて、また順番待ちになった）
        carry = []
        if p.get("date") and str(p["date"]) < today and isinstance(p.get("slugs"), list):
            _tr = store.get("tries") or {}
            carry = [s for s in p["slugs"] if s in items and str((_tr.get(s) or {}).get("date") or "") < str(p["date"])]
        chosen = (carry + [s for s in pick(PER_DAY, items, store, today) if s not in carry])[:PER_DAY]
        store["plan"] = {"date": today, "slugs": chosen}
    done = {s for s, tr in (store.get("tries") or {}).items() if tr.get("date") == today}
    return [s for s in chosen if s not in done][:max(0, n)]


def next_items(n: int, store_path: str = "", today: str = "", items=None, order_path: str = "") -> list:
    store_path = store_path or STORE
    store = read_store(store_path, order_path)
    today = today or _today()
    out = plan_today(n, items if items is not None else targets(), store, today)
    _replace_bytes(store_path, _store_bytes(store))
    return out


# ---------------------------------------------------------------- 点検

def mismatches(rows, store: dict) -> list:
    """★外の値と、チェッカーのリセット後の線の食い違い★（止めない・2AIが点検する一覧）
    5.6枚か交換率を選ばない線の機種だけ見る。★食い違い＝誤りではない★（基準が同じとは限らない）"""
    import build_hub_pages as _bh
    out = []
    for r in _bh.dataset_C(_bh.ranking_pool(rows)):
        rec = (store.get("records") or {}).get(r["slug"])
        if not rec or rec.get("state") != "EV" or r["ratelabel"] not in ("5.6枚", "チェッカー基準"):
            continue
        if rec["ev_yen"] > 0 and r["rline"] != 0:
            out.append(f"{r['slug']}: 外の値はリセット後0Gからプラスなのに、リセット後の線が{r['rline']}G")
        if rec["ev_yen"] <= 0 and r["rline"] == 0:
            out.append(f"{r['slug']}: 外の値はリセット後0Gからプラスではないのに、リセット後の線が0G")
    return out


def unpublished_order() -> str:
    """★並び順のファイルに、コミットしていない変更があるか★（空＝無い）。git が読めなければ理由を返す"""
    import subprocess
    try:
        r = subprocess.run(["git", "status", "--porcelain", "--", "assets/data/reset-ev-order.json"],
                           cwd=BASE, capture_output=True, text=True, timeout=30)
    except Exception as e:                       # noqa: BLE001
        return f"git に問い合わせできません: {type(e).__name__}"
    if r.returncode != 0:
        return "git に問い合わせできません"
    return "コミットしていない変更があります" if r.stdout.strip() else ""


def check(store_path: str = "", order_path: str = "", today: str = "", rows=None) -> int:
    today = today or _today()
    try:
        store = read_store(store_path, order_path)
        order = read_order(order_path)
    except Exception as e:                       # noqa: BLE001
        print(f"★控えか並び順を読めません: {type(e).__name__}: {e}★")
        return 2
    rc = 0
    if order != order_from(store):
        print("★公開の並び順が控えから作ったものと違います★（--apply で作り直す）")
        rc = 1
    t = _dt.date.fromisoformat(today)
    if rows is None:
        try:
            import build_hub_pages as _bh
            rows = _bh.load_rows()
        except Exception as e:                   # noqa: BLE001
            print(f"★機種データを読めません: {e}★")
            return 2
    tg = targets(rows)
    # ★古さを見るのは、いまの表の機種だけ★（Codex design2 の6）＝表から外れた機種には割り当てが来ないので
    #   ずっと警告に残る。★60日は知らせる線で、載せる期限ではない★（古くても並びには残す・目安の並び順なので）
    old = [s for s, r in store["records"].items()
           if s in tg and (t - _dt.date.fromisoformat(r["checked"])).days > STALE_DAYS]
    if old:
        print(f"{STALE_DAYS}日より前に確かめたままの機種: {len(old)}件（{', '.join(sorted(old)[:5])}）")
        rc = 1
    # ★停滞＝最後に確かめ終えた日から／一度も無ければ始めた日から★（Codex impl の3）
    last = max([r["checked"] for r in store["records"].values()] or [""])
    base = last or store.get("started") or ""
    # ★★一度も着手していないのに対象があるなら、それも止まっている★★（2026-11-10・Codexの3回目の洗い出し）＝
    #   直す前は控えが無いと起点が空で、STEP 6-E が初回から飛ばされ続けても0で返していた
    if not base and tg:
        print(f"対象が{len(tg)}機種あるのに、一度も確かめに行っていません（夕方の STEP 6-E が動いていない）")
        rc = 1
    if base and (t - _dt.date.fromisoformat(base)).days >= STALL_DAYS:
        print(f"{STALL_DAYS}日以上、1件も確かめ終えていません（"
              + (f"最後 {last}" if last else f"始めた日 {base}・まだ0件") + "）")
        rc = 1
    # ★並び順を書いたのに、まだ公開していない★（Codex impl の2）＝ページを作る前に止まると
    #   控えと並び順は一致したまま残り、夜の新台公開の一致確認も止まる。本番の置き場のときだけ見る
    if (order_path or ORDER) == ORDER:
        pend = unpublished_order()
        if pend:
            print("★並び順がまだ公開されていません★（" + pend + "）"
                  "→ build_hub_pages.py --legacy・版上げ・コミット・push")
            rc = 1
    n_ev = sum(1 for s in tg if (store["records"].get(s) or {}).get("state") == "EV")
    n_no = sum(1 for s in tg if (store["records"].get(s) or {}).get("state") == "NO_EV")
    print(f"表の{len(tg)}機種のうち、お得さを確かめた機種 {n_ev}・値が見つからなかった機種 {n_no}")
    for m in mismatches(rows, store):
        print("食い違い（2AIで点検）: " + m)
    if rc == 0:
        print("問題ありません")
    return rc


# ---------------------------------------------------------------- 試験

def _raises(fn) -> bool:
    try:
        fn()
    except EvError:
        return True
    return False


def selftest() -> int:
    import tempfile
    results = []

    def t(name, cond):
        results.append((name, bool(cond)))
        print(("✅ " if cond else "❌ ") + name)

    page = ("<html><body><h2>リセット期待値【暫定版】</h2><table>"
            "<tr><th>打ち出し</th><th>等価交換</th><th>5.6枚交換</th></tr>"
            "<tr><td>0</td><td>-1195円</td><td>-2,186円</td></tr>"
            "<tr><td>50</td><td>-747円</td><td>-1745円</td></tr></table>"
            "<p>算出条件 設定1・AT終了後即ヤメ・閉店欠損は考慮しない</p>"
            "<h2>天井期待値（通常時）の表です</h2>"
            "<h2>天井短縮あり時の天井期待値</h2>"
            "<p>設定変更時は天井が428Gに短縮される。</p>"
            "<p>ST終了後は天井が428Gに短縮される。</p>"
            "<p>設定変更時は朝一の挙動が変わる。</p></body></html>")
    url = "https://nana-press.com/kaiseki/machine/1/2/"
    good = {"slug": "aaa", "state": "EV", "ev_yen": -2186, "site": "nana-press", "url": url,
            "quotes": {"title": "リセット期待値【暫定版】", "header": "打ち出し 等価交換 5.6枚交換",
                       "row": "0 -1195円 -2,186円", "conditions": "設定1・AT終了後即ヤメ・閉店欠損は考慮しない"},
            "conditions": {"rate": "5.6枚交換", "money": "記載なし", "setting": "設定1",
                           "stop": "AT終了後即ヤメ", "not_included": "閉店欠損"},
            "by": "claude,codex", "why": "なな徹のリセット期待値表の0G行・5.6枚の列を採った"}
    f = lambda u: page  # noqa: E731

    def rec_of(d):
        try:
            return build_record(d, fetch=f, today="2026-11-09")
        except EvError as e:
            return str(e)

    r = rec_of(json.loads(json.dumps(good)))
    t("正しい決定から記録を作れる", isinstance(r, dict) and r["ev_yen"] == -2186)

    def bad(mut, why):
        d = json.loads(json.dumps(good))
        mut(d)
        got = rec_of(d)
        t(f"断る: {why}", isinstance(got, str))
    bad(lambda d: d.update(ev_yen=2186), "符号の違う金額（-2186 をプラスで書く）")
    bad(lambda d: d.update(ev_yen=-218), "桁の違う金額")
    bad(lambda d: d["quotes"].update(row="0 -1195円 -2,186円 なし"), "本文に無い引用")
    # ★ページに実在する別の表題で試す★（無い引用だと、手前の「本文に無い」で止まり、この守りを試さない）
    bad(lambda d: d["quotes"].update(title="天井期待値（通常時）の表です"), "表題にリセットの語が無い")
    # ★★表の題にリセットの語が無い「天井短縮時」の表（2026-11-27）★★＝なな徹は設定変更でも
    #   ほかの契機でも短縮される機種で、表を「天井短縮あり時」とだけ題する。
    #   設定変更で短縮されるという逐語（shortening）が同じページに在れば、その表を受け取る。
    _sh = lambda d, s: d["quotes"].update(title="天井短縮あり時の天井期待値", shortening=s)  # noqa: E731
    d_sh = json.loads(json.dumps(good))
    _sh(d_sh, "設定変更時は天井が428Gに短縮される。")
    r_sh = rec_of(d_sh)
    t("表の題にリセットの語が無くても、設定変更で短縮される逐語があれば受け取る",
      isinstance(r_sh, dict) and r_sh["quotes"].get("shortening") == "設定変更時は天井が428Gに短縮される。")
    bad(lambda d: _sh(d, "ST終了後は天井が428Gに短縮される。"), "短縮の逐語に設定変更・リセットの語が無い")
    bad(lambda d: _sh(d, "設定変更時は朝一の挙動が変わる。"), "設定変更の逐語に短縮の語が無い")
    bad(lambda d: _sh(d, "設定変更時は天井が400Gに短縮される。"), "短縮の逐語が本文に無い")
    bad(lambda d: d["quotes"].update(title="天井短縮あり時の天井期待値"), "表の題にリセットの語が無く、短縮の逐語も無い")
    bad(lambda d: d["quotes"].update(extra="設定変更時は天井が428Gに短縮される。"), "決まっていない引用の鍵")
    bad(lambda d: d["quotes"].update(header="打ち出し 等価交換 だけ"), "見出しに5.6が無い")
    bad(lambda d: d.update(url="https://example.com/x"), "名簿に無いサイト")
    bad(lambda d: d.update(url="https://pachiseven.jp/machines/1", site="pachiseven"),
        "通信の名簿で用途を許していないサイト（パチ7）")
    bad(lambda d: d.update(url="http://nana-press.com/kaiseki/machine/1/2/"), "https でないURL")
    bad(lambda d: d.update(by="claude"), "判断者が1人")
    bad(lambda d: d.update(why="短い"), "理由が短い")
    bad(lambda d: d["conditions"].update(rate="等価"), "交換率が5.6枚でない")
    bad(lambda d: d["conditions"].pop("stop"), "条件の欄が足りない")
    bad(lambda d: d.update(ev_yen="−2186"), "金額が整数でない")
    t("プラスの金額は直前にマイナスが無いときだけ", signed_amount_in(316, "150 316円 -701円")
      and not signed_amount_in(701, "150 316円 -701円") and signed_amount_in(-701, "150 316円 -701円"))
    t("全角のマイナスも符号として読む", signed_amount_in(-2186, "0 －2,186円"))
    t("桁区切りの有無は同じ金額", signed_amount_in(-2186, "0 -2186円") and signed_amount_in(-2186, "0 -2,186円"))
    t("先頭の数字の一部を金額と読まない", not signed_amount_in(186, "0 -2186円"))
    bad_fetch = rec_of_err = None
    try:
        build_record(json.loads(json.dumps(good)), fetch=lambda u: (_ for _ in ()).throw(OSError("x")),
                     today="2026-11-09")
        bad_fetch = False
    except EvError:
        bad_fetch = True
    t("取り直せなければ書かない", bad_fetch)

    # ★★表が画像だけのとき（2026-12-13）★★＝2AIの読みが一致し、画像がページに載っていて、取り直した指紋が同じときだけ
    img_url = "https://www.slopachi-quest.com/wp-content/uploads/2023/10/abc.png"
    img_page = ("<html><body><h4>天井期待値</h4><picture>"
                "<source srcset=\"" + img_url + ".webp 500w\" type=\"image/webp\">"
                "<img src=\"https://www.slopachi-quest.com/wp-content/uploads/2023/10/abc-250x236.png\" "
                "alt=\"スマスロ転スラ リセット時の天井期待値\" srcset=\"" + img_url + " 500w\"></picture>"
                "<img src=\"https://www.slopachi-quest.com/wp-content/uploads/2023/10/other.png\" alt=\"スマスロ転スラ 天井期待値\">"
                "<p>【算出条件】設定変更後は推定全リセット店舗の朝一1回目のデータのみ。AT終了後即やめ。</p>"
                "<p>設定変更時は天井が600Gに短縮される。</p></body></html>")
    img_bytes = b"\x89PNG-fake-image-bytes"
    img_sha = "sha256:" + hashlib.sha256(img_bytes).hexdigest()
    page_url2 = "https://slopachi-quest.com/article/tensura-tenjou/"
    rd = {"title": "【転スラ】リセット｜天井期待値（10/21 現在）", "header": "5.6枚現金", "row": "0G", "cell": "-4017円"}
    good_img = {"slug": "aaa", "state": "EV", "ev_yen": -4017, "site": "slopachi-quest", "url": page_url2,
                "quotes": {"conditions": "設定変更後は推定全リセット店舗の朝一1回目のデータのみ。"},
                "image": {"url": img_url, "sha256": img_sha, "alt": "スマスロ転スラ リセット時の天井期待値",
                          "reads": {"claude": dict(rd), "codex": dict(rd)}},
                "conditions": {"rate": "5.6枚交換", "money": "現金投資", "setting": "設定不問",
                               "stop": "AT終了後即やめ", "not_included": "着席から40G以内の当選"},
                "by": "claude,codex", "why": "スロパチクエストのリセット時の天井期待値の画像の0G・5.6枚現金を2AIが読んだ"}
    fi_ = lambda u: img_page  # noqa: E731
    ifetch = lambda u: (img_bytes, u, "image/png")  # noqa: E731

    def rec_img(d, imf=ifetch):
        try:
            return build_record(d, fetch=fi_, today="2026-12-13", image_fetch=imf)
        except EvError as e:
            return str(e)
        except Exception as e:                   # noqa: BLE001  ★落ちたのを「断った」と数えない★
            return f"例外 {type(e).__name__}"
    r_img = rec_img(json.loads(json.dumps(good_img)))
    t("★画像の表：2AIの読みが一致し、画像がページにあり指紋が同じなら記録できる★",
      isinstance(r_img, dict) and r_img["ev_yen"] == -4017 and r_img["image"]["sha256"] == img_sha)
    t("　記録を読み直しても決まりに合う（読むたびに同じ検査）", isinstance(r_img, dict) and record_problems("aaa", r_img) == [])

    def bad_img(mut, why, imf=ifetch, word=""):
        d = json.loads(json.dumps(good_img))
        mut(d)
        got = rec_img(d, imf)
        t(f"画像の道で断る: {why}", isinstance(got, str) and not got.startswith("例外") and word in got)
    bad_img(lambda d: d["image"]["reads"]["codex"].update(cell="-4071円"), "2人の読みが違う（セル）")
    bad_img(lambda d: d["image"]["reads"]["codex"].update(header="5.6枚持×500枚"), "2人の読みが違う（列）")
    bad_img(lambda d: d["image"]["reads"].pop("codex"), "読みが1人分しかない")
    bad_img(lambda d: d["image"]["reads"].update(gemini=dict(rd)), "判断者（by）に無い読み手がいる")
    bad_img(lambda d: d["image"]["reads"]["claude"].pop("row"), "読みの項目が足りない")
    bad_img(lambda d: d.update(ev_yen=4017), "金額の符号が読みと違う")
    bad_img(lambda d: d.update(ev_yen=-401), "金額の桁が読みと違う")
    _hdr = lambda d: [r.update(header="5枚等価") for r in d["image"]["reads"].values()]  # noqa: E731
    bad_img(_hdr, "2人とも見出しを5.6の列でないと読んだ")
    _ttl = lambda d: ([r.update(title="【転スラ】天井期待値") for r in d["image"]["reads"].values()],  # noqa: E731
                      d["image"].update(url="https://www.slopachi-quest.com/wp-content/uploads/2023/10/other.png",
                                        alt="スマスロ転スラ 天井期待値"))
    bad_img(_ttl, "題の読みにも alt にもリセットの語が無い（通常時の表）")
    d_sh2 = json.loads(json.dumps(good_img))
    _ttl(d_sh2)
    d_sh2["quotes"]["shortening"] = "設定変更時は天井が600Gに短縮される。"
    r_sh2 = rec_img(d_sh2)
    t("　（対照）設定変更で短縮される逐語があれば、題にリセットの語が無い画像も受け取る", isinstance(r_sh2, dict))
    bad_img(lambda d: d["image"].update(url="https://www.slopachi-quest.com/wp-content/uploads/2023/10/zzz.png"),
            "ページに載っていない画像", word="載っていません")
    bad_img(lambda d: d["image"].update(alt="スマスロ転スラ リセット時の天井期待値（別）"), "alt がページと違う")
    bad_img(lambda d: d["image"].update(url="https://nana-press.com/wp-content/uploads/abc.png"), "ページと別のサイトの画像")
    bad_img(lambda d: None, "画像が差し替わった（取り直した指紋が違う）",
            imf=lambda u: (b"other-bytes", u, "image/png"))
    bad_img(lambda d: None, "画像の到達先が別のサイト",
            imf=lambda u: (img_bytes, "https://evil.example/x.png", "image/png"))
    bad_img(lambda d: None, "画像を取り直せない",
            imf=lambda u: (_ for _ in ()).throw(OSError("x")))
    bad_img(lambda d: d["quotes"].update(conditions="ページに無い算出条件の文です。"), "算出条件の引用がページに無い")
    bad_img(lambda d: d["quotes"].update(row="設定変更時は天井が600Gに短縮される。"), "画像の道で文字の行の引用を混ぜる（ページに在る文でも）",
            word="conditions だけ")
    bad_img(lambda d: d["image"].update(sha256="sha256:abc"), "指紋の形が違う")
    _two = lambda d: [r.update(cell="-4017円 / -300円") for r in d["image"]["reads"].values()]  # noqa: E731
    bad_img(_two, "セルの読みに金額が2つある（Codex review413 の1）")
    _sp = lambda d: [r.update(cell="-40 17円") for r in d["image"]["reads"].values()]  # noqa: E731
    bad_img(_sp, "セルの数字の途中に空白がある（「-40 17円」を -4017 と読まない・review414 の2）")
    for _h in ("15.6枚現金", "156枚現金", "5.65枚現金"):
        bad_img(lambda d, _h=_h: [r.update(header=_h) for r in d["image"]["reads"].values()],
                f"見出しが5.6と別の数（{_h}・review414 の3）")
    t("　（対照）見出しの「5.6枚現金」「56枚」は通る形", bool(_RATE56.search(flat("5.6枚現金")))
      and bool(_RATE56.search(flat("56枚交換"))))
    _hd = good_img["image"]["reads"]["claude"]
    t("★見出しは空白を詰めずに見る（「設定1 5.6枚現金」は通り、「5 6枚」は通らない・review416 の3）★",
      not image_problems(dict(good_img["image"], reads={k: dict(_hd, header="設定1 5.6枚現金") for k in ("claude", "codex")}),
                         good_img, good_img["quotes"])
      and image_problems(dict(good_img["image"], reads={k: dict(_hd, header="5 6枚現金") for k in ("claude", "codex")}),
                         good_img, good_img["quotes"]) != [])
    for _order in (("codex", "claude"), ("claude", "codex")):
        _rd2 = {_order[0]: dict(_hd, header="56枚現金"), _order[1]: dict(_hd, header="5 6枚現金")}
        _rd3 = {_order[0]: dict(_hd, header="5 6枚現金"), _order[1]: dict(_hd, header="56枚現金")}
        t(f"　悪い読みが先頭（{_order[0]}）でも断る（末尾だけ確かめる戻りも捕まえる）",
          image_problems(dict(good_img["image"], reads=_rd3), good_img, good_img["quotes"]) != [])
        t(f"★見出しは2人分とも確かめる（片方だけ「5 6枚」でも、並び順 {_order[0]} 先でも断る・review417）★",
          image_problems(dict(good_img["image"], reads=_rd2), good_img, good_img["quotes"]) != [])
    _FINAL["https://slopachi-quest.com/article/rel/"] = "https://www.slopachi-quest.com/article/rel/"
    t("★相対URLの画像は、転送後の最終URLで解決する（review416 の2）★",
      "https://www.slopachi-quest.com/wp-content/uploads/r.png" in page_images(
          "<img src=\"/wp-content/uploads/r.png\" alt=\"リセット時の表の画像\">",
          _base("https://slopachi-quest.com/article/rel/")))
    _FINAL.pop("https://slopachi-quest.com/article/rel/", None)
    for _h in ("5枚等価 (56G)", "5.6%"):
        bad_img(lambda d, _h=_h: [r.update(header=_h) for r in d["image"]["reads"].values()],
                f"見出しの5.6が交換率の書き方でない（{_h}・review415 の2）")
    _ord = json.loads(json.dumps(good_img))
    _ord["image"]["reads"]["codex"]["cell"] = "-40 17円"
    _ord2 = json.loads(json.dumps(_ord))
    _ord2["image"]["reads"] = {"codex": _ord["image"]["reads"]["codex"], "claude": _ord["image"]["reads"]["claude"]}
    t("★セルは読み手ごとに読む（片方が「-40 17円」なら、並び順によらず断る・review415 の1）★",
      isinstance(rec_img(_ord), str) and isinstance(rec_img(_ord2), str))
    t("★srcset の候補は HTML の決まりどおりに切る（URLの中の「,」で切らない・review415 の3）★",
      srcset_urls("a/table,large.png 500w, b.png 250w") == ["a/table,large.png", "b.png"]
      and srcset_urls("x.png 1x,y.png 2x") == ["x.png", "y.png"] and srcset_urls("z.png") == ["z.png"])
    t("セルの読みは符号つきの金額1つだけ（桁区切り・全角のマイナス・▲は読む）",
      cell_amount("-4,017円") == -4017 and cell_amount("－4017円") == -4017 and cell_amount("▲4017円") == -4017
      and cell_amount("4017円") == 4017 and cell_amount("+4017円") == 4017
      and cell_amount("-4017円 / -300円") is None and cell_amount("約-4017円") is None and cell_amount("-4017") is None)
    _null = json.loads(json.dumps(good))
    _null["image"] = None
    try:
        build_record(_null, fetch=f, today="2026-11-09")
        _null_ok = False
    except EvError as e:
        _null_ok = "conditions だけ" in str(e) or "image は" in str(e)
    except Exception:                            # noqa: BLE001
        _null_ok = False
    t("★image が null でも落ちずに断る（文字の道へ落とさない・Codex review413 の5）★", _null_ok)
    _vid = ("<video><source srcset=\"https://www.slopachi-quest.com/wp-content/uploads/v.png 500w\"></video>"
            "<img src=\"https://www.slopachi-quest.com/wp-content/uploads/i.png\" alt=\"別の画像の説明文です\">"
            "<template><img src=\"https://www.slopachi-quest.com/wp-content/uploads/t.png\" alt=\"テンプレートの画像です\"></template>"
            "<img src=\"https://www.slopachi-quest.com/wp-content/uploads/d.png\" alt=\"リセット時の表の画像\">"
            "<img src=\"https://www.slopachi-quest.com/wp-content/uploads/d.png\" alt=\"通常時の表の画像です\">")
    _pi = page_images(_vid, page_url2)
    t("★video の source は数えない（後ろの img の alt を付けない）★",
      "https://www.slopachi-quest.com/wp-content/uploads/v.png" not in _pi)
    t("★template の中の画像は数えない★", "https://www.slopachi-quest.com/wp-content/uploads/t.png" not in _pi)
    _srcpic = ("<picture><source src=\"https://www.slopachi-quest.com/wp-content/uploads/s.png\">"
               "<img src=\"https://www.slopachi-quest.com/wp-content/uploads/m.png\" alt=\"リセット時の表の画像\"></picture>")
    t("★picture の中でも source の src は画像の候補にしない（srcset だけ・review414 の1）★",
      "https://www.slopachi-quest.com/wp-content/uploads/s.png" not in page_images(_srcpic, page_url2))
    t("★同じURLに違う alt があれば、どの画像か決められないので None★",
      _pi.get("https://www.slopachi-quest.com/wp-content/uploads/d.png", "x") is None)
    _amb = img_page.replace("</body>", "<img src=\"" + img_url + "\" alt=\"スマスロ転スラ 天井期待値\"></body>")
    try:
        check_image(good_img["image"], "slopachi-quest", _amb, page_url2, image_fetch=ifetch)
        _amb_ok = False
    except EvError as e:
        _amb_ok = "違う alt" in str(e)
    t("★同じ画像URLに違う alt が付いたページでは受け取らない★", _amb_ok)
    import new_machine_watch as _nmw
    t("★画像の中身がその種類の頭で始まるときだけ受け取る★",
      _nmw.image_magic_ok(b"\x89PNG\r\n\x1a\nxxxx", "image/png") and not _nmw.image_magic_ok(b"<html>", "image/png")
      and _nmw.image_magic_ok(b"\xff\xd8\xffxx", "image/jpeg") and _nmw.image_magic_ok(b"RIFF1234WEBPxx", "image/webp")
      and not _nmw.image_magic_ok(b"\x89PNG\r\n\x1a\n", "image/jpeg"))
    t("★page_images は picture の source の srcset も、その img の alt で拾う★",
      page_images(img_page, page_url2).get(img_url + ".webp") == "スマスロ転スラ リセット時の天井期待値")
    with tempfile.TemporaryDirectory() as tdi:
        got_i = image_get(page_url2, img_url, "aaa", fetch=fi_, image_fetch=ifetch, out_dir=tdi)
        t("★画像を取ると指紋と alt を返し、置き場に1枚置く★",
          got_i["sha256"] == img_sha and os.path.isfile(got_i["path"]) and got_i["alt"].endswith("天井期待値"))
        t("★ページに載っていない画像は取らない★", _raises(lambda: image_get(
            page_url2, "https://www.slopachi-quest.com/wp-content/uploads/zzz.png", "aaa",
            fetch=fi_, image_fetch=ifetch, out_dir=tdi)))
        open(os.path.join(tdi, "aaa_b_0123abcd.png"), "wb").write(b"x")
        t("★消すのはその機種の分だけ（似た名前の機種の画像は残す）★",
          image_clean("aaa", tdi) == 1 and os.path.isfile(os.path.join(tdi, "aaa_b_0123abcd.png")))
        dpi = os.path.join(tdi, "dec.json")
        spi, opi = os.path.join(tdi, "s.json"), os.path.join(tdi, "o.json")
        with open(dpi, "w", encoding="utf-8") as fh:
            json.dump(good_img, fh, ensure_ascii=False)
        got_i2 = image_get(page_url2, img_url, "aaa", fetch=fi_, image_fetch=ifetch, out_dir=tdi)
        keep_t = globals()["targets"]
        globals()["targets"] = lambda rows=None: ["aaa"]
        try:
            rc_i = apply(dpi, store_path=spi, order_path=opi, fetch=fi_, rows=[{"slug": "aaa"}],
                         today="2026-12-13", image_fetch=ifetch, image_dir=tdi)
        finally:
            globals()["targets"] = keep_t
        t("★画像の決定を書けて、読み終えた画像は消える（指紋だけ残る）★",
          rc_i == CHANGED and read_order(opi) == ["aaa"] and not os.path.exists(got_i2["path"])
          and read_store(spi, opi)["records"]["aaa"]["image"]["sha256"] == img_sha)
        # ★消せなくても書けた結果（10）は変えない★（Codex review413 の4）
        spj, opj = os.path.join(tdi, "s2.json"), os.path.join(tdi, "o2.json")
        keep_clean = globals()["image_clean"]
        globals()["image_clean"] = lambda slug="", out_dir="": (_ for _ in ()).throw(PermissionError("使用中"))
        globals()["targets"] = lambda rows=None: ["aaa"]
        try:
            rc_j = apply(dpi, store_path=spj, order_path=opj, fetch=fi_, rows=[{"slug": "aaa"}],
                         today="2026-12-13", image_fetch=ifetch, image_dir=tdi)
        except Exception:                        # noqa: BLE001
            rc_j = "例外"
        finally:
            globals()["image_clean"] = keep_clean
            globals()["targets"] = keep_t
        t("★読み終えた画像を消せなくても、書けたなら10を返す（公開を止めない）★", rc_j == CHANGED)

    # 並び順
    st = empty_store()
    st["records"] = {"b": dict(r, ev_yen=500), "a": dict(r, ev_yen=500), "c": dict(r, ev_yen=-3000),
                     "d": {"state": "NO_EV", "searched": [url], "by": "claude,codex",
                           "why": "なな徹にリセット期待値の表が無かった", "checked": "2026-11-09"}}
    t("並び順は金額の大きい順・同額は slug 順・NO_EV は入れない", order_from(st) == ["a", "b", "c"])
    t("マイナスの機種も並び順に入る", "c" in order_from(st))
    with tempfile.TemporaryDirectory() as td:
        sp, op = os.path.join(td, "s.json"), os.path.join(td, "o.json")
        dp = os.path.join(td, "d.json")
        with open(dp, "w", encoding="utf-8") as fh:
            json.dump(good, fh, ensure_ascii=False)
        rows = [{"slug": "aaa"}]
        import build_hub_pages as _bh
        keep_targets = globals()["targets"]
        globals()["targets"] = lambda rows=None: ["aaa", "bbb"]
        try:
            rc = apply(dp, store_path=sp, order_path=op, fetch=f, rows=rows, today="2026-11-09")
            t("書けたら並び順が変わったと返す（10）", rc == CHANGED and read_order(op) == ["aaa"])
            t("書いたあと --check の並び順は一致", read_order(op) == order_from(read_store(sp)))
            rc2 = apply(dp, store_path=sp, order_path=op, fetch=f, rows=rows, today="2026-11-09")
            t("同じ決定をもう一度書いても並び順は変わらない（0）", rc2 == 0)
            with open(dp, "w", encoding="utf-8") as fh:
                json.dump(dict(good, slug="zzz"), fh, ensure_ascii=False)
            t("表に無い機種の EV は断る", apply(dp, store_path=sp, order_path=op, fetch=f, rows=rows,
                                             today="2026-11-09") == 1)
            with open(dp, "w", encoding="utf-8") as fh:
                json.dump(dict(good, quotes=dict(good["quotes"], row="0 -1195円 -9,999円")),
                          fh, ensure_ascii=False)
            before = open(sp, "rb").read()
            t("引用が無ければ記録を書き換えない", apply(dp, store_path=sp, order_path=op, fetch=f,
                                                    rows=rows, today="2026-11-10") == 1
              and open(sp, "rb").read() == before)
            tried("bbb", "UNREADABLE", store_path=sp, today="2026-11-10", order_path=op)
            s2 = read_store(sp, op)
            t("試しただけでは記録も並び順も変わらない", "bbb" not in s2["records"]
              and read_order(op) == ["aaa"] and s2["tries"]["bbb"]["result"] == "UNREADABLE")
            # 並び順の書き込みが落ちたら控えも戻す
            keep_rep = globals()["_replace_bytes"]
            calls = {"n": 0}

            def boom(path, data):
                calls["n"] += 1
                if path == op:
                    raise OSError("書けない")
                keep_rep(path, data)
            globals()["_replace_bytes"] = boom
            # bbb を aaa より上に入れる決定＝並び順が変わる（-1195 は行の引用にある）
            with open(dp, "w", encoding="utf-8") as fh:
                json.dump(dict(good, slug="bbb", ev_yen=-1195), fh, ensure_ascii=False)
            before_s = open(sp, "rb").read()
            try:
                apply(dp, store_path=sp, order_path=op, fetch=f, rows=rows, today="2026-11-11")
                fell = False
            except OSError:
                fell = True
            globals()["_replace_bytes"] = keep_rep
            t("並び順を書けなければ控えも元へ戻す（全か無か）", fell and open(sp, "rb").read() == before_s)
            # ★控えが消えたのを最初の日と取り違えない★（Codex impl の1）
            os.rename(sp, sp + ".bak")
            try:
                read_store(sp, op)
                lost_ok = False
            except EvError:
                lost_ok = True
            t("★控えが無いのに公開の並び順があれば、読まずに止める★", lost_ok)
            t("★控えが無いときは書かない（並び順を1件で作り直さない）★",
              apply(dp, store_path=sp, order_path=op, fetch=f, rows=rows, today="2026-11-11") == 2
              and read_order(op) == ["aaa"] and not os.path.exists(sp))
            t("★控えが無いときは、試した記録・割り当ても作らない★",
              _raises(lambda: tried("bbb", "ERROR", store_path=sp, order_path=op, today="2026-11-11"))
              and _raises(lambda: next_items(5, store_path=sp, order_path=op, today="2026-11-11",
                                             items=["aaa"]))
              and not os.path.exists(sp))
            os.rename(sp + ".bak", sp)
            # ★一度も成功しないまま止まっても知らせる★（Codex impl の3）
            keep_mm = globals()["mismatches"]
            globals()["mismatches"] = lambda rows, store: []
            sp2 = os.path.join(td, "s2.json")
            op2 = os.path.join(td, "o2.json")
            tried("aaa", "UNREADABLE", store_path=sp2, order_path=op2, today="2026-11-01")
            tried("aaa", "UNREADABLE", store_path=sp2, order_path=op2, today="2026-11-08")
            t("★成功0件のまま始めた日から3日以上たてば知らせる（再試行で日付が進んでも）★",
              check(store_path=sp2, order_path=op2, today="2026-11-08", rows=rows) == 1)
            t("始めたばかりなら知らせない",
              check(store_path=sp2, order_path=op2, today="2026-11-02", rows=rows) == 0)
            sp3 = os.path.join(td, "s3.json")
            op3 = os.path.join(td, "o3.json")
            t("★★控えが無い（一度も着手していない）のに対象があれば知らせる★★（直す前は0で返した）",
              check(store_path=sp3, order_path=op3, today="2026-11-10", rows=rows) == 1)
            globals()["mismatches"] = keep_mm
        finally:
            globals()["targets"] = keep_targets
        # 読む側の検査
        for bad_o, why in (({"schema": "x", "order": []}, "形の違う並び順"),
                           ({"schema": ORDER_SCHEMA, "order": ["a", "a"]}, "同じ機種が2回"),
                           ({"schema": ORDER_SCHEMA, "order": ["A-1"]}, "slug の形でない")):
            with open(op, "w", encoding="utf-8") as fh:
                json.dump(bad_o, fh)
            try:
                read_order(op)
                ok = False
            except EvError:
                ok = True
            t(f"並び順を読む側が断る: {why}", ok)
        t("並び順が無ければ空", read_order(os.path.join(td, "none.json")) == [])

    # 割り当て
    st = empty_store()
    items = ["a", "b", "c", "d", "e", "f", "g"]
    st["tries"] = {"a": {"date": "2026-11-08", "result": "EV"}, "b": {"date": "2026-11-09", "result": "ERROR"},
                   "c": {"date": "2026-11-05", "result": "UNREADABLE"}}
    st["records"] = {"a": {"checked": "2026-11-08"}}
    got = pick(5, items, st, "2026-11-10")
    t("まだ試していない機種が先・失敗して2日たっていない機種は外す",
      got == ["d", "e", "f", "g", "c"])
    st_m = empty_store()
    st_m["tries"] = {s: {"date": "2026-11-01", "result": ("ERROR" if s in "abc" else "EV")} for s in items}
    st_m["records"] = {s: {"checked": "2026-11-01"} for s in "defg"}
    t("★失敗のやり直しと、確かめた機種の取り直しは交互★",
      pick(4, items, st_m, "2026-11-10") == ["a", "d", "b", "e"])
    # ★★前の日にはじめてやり切れなかった機種は、翌日に先頭で1回やり直す★★（2026-11-25・運営者「見送られたことは次優先的に処理」）
    st_f = json.loads(json.dumps(st))
    st_f["tries"]["b"]["fails"] = 1
    t("★★前の日にはじめてやり切れなかった機種は、まだ試していない機種より先★★（直す前は2日あけ、戻っても後ろ）",
      pick(3, items, st_f, "2026-11-10") == ["b", "d", "e"])
    st_f["tries"]["b"]["fails"] = 2
    t("　続けて2回なら日をあける（毎日の枠を占めない）", "b" not in pick(7, items, st_f, "2026-11-10"))
    with tempfile.TemporaryDirectory() as _tdf:
        _sp = os.path.join(_tdf, "ev.json")
        _op = os.path.join(_tdf, "order.json")
        _r1 = tried("zz", "ERROR", _sp, "2026-11-08", _op)
        _r2 = tried("zz", "UNREADABLE", _sp, "2026-11-09", _op)
        t("　続けてやり切れなかった回数を数える", _r1.get("fails") == 1 and _r2.get("fails") == 2)
    t("★NO_EV はなな徹を見た記録が要る★",
      record_problems("x", {"state": "NO_EV", "searched": ["https://www.slopachi-quest.com/article/x/"],
                            "by": "claude,codex", "why": "スロパチクエストに表が無かったので値なし",
                            "checked": "2026-11-09"}) != []
      and record_problems("x", {"state": "NO_EV", "searched": [url], "by": "claude,codex",
                                "why": "なな徹にリセット期待値の表が無かったので値なし",
                                "checked": "2026-11-09"}) == [])
    st2 = json.loads(json.dumps(st))
    p1 = plan_today(5, items, st2, "2026-11-10")
    st2["tries"]["d"] = {"date": "2026-11-10", "result": "EV"}
    p2 = plan_today(5, items, st2, "2026-11-10")
    t("同じ日は同じ割り当てを使い回し、試した分は差し引く", p1[1:] == p2 and len(p2) == 4)
    st3 = json.loads(json.dumps(st2))
    p3 = plan_today(PER_DAY, ["h"] + items, st3, "2026-11-11")
    t("★★前の日の割り当てで手を付けられなかった機種は、今日の先頭に引き継ぐ★★（Codexの4回目の指摘）"
      "／まだ試していない新しい機種（h）より先",
      p3[:4] == p1[1:] and p3[4] == "h")
    ok_n = sum(1 for _n, c in results if c)
    print(f"\n{ok_n}/{len(results)} 合格")
    return 0 if ok_n == len(results) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--next", type=int)
    ap.add_argument("--apply")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--tried")
    ap.add_argument("--result")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--rebuild-order", action="store_true")
    ap.add_argument("--image-list", metavar="PAGE_URL")
    ap.add_argument("--image-get", nargs=2, metavar=("PAGE_URL", "IMAGE_URL"))
    ap.add_argument("--image-clean", action="store_true")
    ap.add_argument("--slug", default="")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.check:
        return check()
    if a.rebuild_order:
        # ★途中で止まって並び順だけ古いときの戻し方★（Codex design2 の8）＝控えから作り直すだけ
        try:
            order = order_from(read_store())
        except EvError as e:
            print(f"★作り直しません★ {e}")
            return 2
        if read_order() == order:
            print("並び順は控えと一致しています（変更なし）")
            return 0
        _replace_bytes(ORDER, _order_bytes(order))
        print("並び順を控えから作り直しました（ページを作り直してコミットする）")
        return CHANGED
    if a.image_list:
        # ★ページに載っている画像と alt を並べるだけ★（どれを読むかは2AIが決める）
        try:
            _h = _default_fetch(a.image_list)
            imgs = page_images(_h, _base(a.image_list))
        except Exception as e:                   # noqa: BLE001
            print(f"★ページを取れません★ {type(e).__name__}: {str(e)[:160]}")
            return 1
        for u, alt in imgs.items():
            print(f"{u}\t{alt}")
        return 0
    if a.image_get:
        try:
            got = image_get(a.image_get[0], a.image_get[1], a.slug)
        except EvError as e:
            print(f"★取りません★ {e}")
            return 1
        print(f"画像: {got['path']}")
        print(f"指紋: {got['sha256']}")
        print(f"alt: {got['alt']}")
        print("★Claude は先に自分の読みを書いて封をしてから、Codex に同じ画像を添えて読ませる★"
              "（CODEX_IMAGE=<画像のパス> を付けて codex_with_lock.sh を呼ぶ）")
        return 0
    if a.image_clean:
        print(f"読み終えた画像を{image_clean(a.slug)}件消しました")
        return 0
    if a.apply:
        return apply(a.apply, dry_run=a.dry_run)
    if a.tried:
        try:
            tried(a.tried, a.result or "")
        except EvError as e:
            print(f"★記録しません★ {e}")
            return 1
        print(f"{a.tried}: 試した記録を残しました（{a.result}）")
        return 0
    if a.next is not None:
        for s in next_items(a.next):
            print(s)
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
