# -*- coding: utf-8 -*-
"""kinjo_apply.py — 近所の催しの「追加案」を kinjo.json へ入れて、お知らせ1行・最終更新日・生成・コミットまで回す（2026-12-06 新設）

流れ（けんじ 2026-12-06「自動にして、追加がある時は都度お願いするようにして」）：
  1. kinjo_auto.py（毎月20日以降）が翌月の追加案 JSON を保管庫に書き、けんじへ「◯月の近所の催し N件を載せてよいですか」とメール
  2. けんじがチャットで「◯月分OK」（外す物は番号で）→ リーダーがこれを流す
  3. コミットまで。push はしない（点検の後にリーダーが push）

けんじ 10/21「一度私が選定してから入れましょう」は「案を見てOK／外す番号を返す」形で守る＝OK無しに流さない。
"要確認"（日時・場所を出典で確かめられていない）の件が残っていたら止まる：
  出典で確かめて追加案 JSON の time/place を直し "確認" を "出典で確認済み" にするか、番号で外してから流し直す。

使い方（リポジトリの根で）：
  python _source/kinjo_apply.py 2027-01                 # 全部入れる
  python _source/kinjo_apply.py 2027-01 2 5             # 2番と5番を外す（"2,5" でもよい）
  python _source/kinjo_apply.py 2027-01 --dry-run       # 差分を見せるだけ（何も書かない・生成もコミットもしない）
  python _source/kinjo_apply.py 2027-01 --proposal <追加案.json>   # 保管庫以外の案（kinjo_auto の dryrun など）を使う

リポジトリは public：このファイルに手元のパスを書かない（保管庫の場所は環境変数 KINJO_VAULT か、OSごとの既定）。
"""
import argparse
import datetime as dt
import difflib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# Windows の既定（cp932）だと日本語の表示で UnicodeEncodeError になる（2026-12-21 直し）
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8")

SRC = Path(__file__).resolve().parent
ROOT = SRC.parent
KINJO = SRC / "kinjo.json"
GEN = SRC / "gen_sites.py"
DROP_KEYS = ("確認", "出典", "no")   # 追加案だけの欄＝kinjo.json には入れない
OK_MARK = "出典で確認済み"


def vault():
    """保管庫の場所。環境変数 KINJO_VAULT が先。無ければ Google Drive の中を探す（public なのでパスを書かない）"""
    if os.environ.get("KINJO_VAULT"):
        return Path(os.environ["KINJO_VAULT"])
    if sys.platform == "darwin":
        hits = sorted((Path.home() / "Library" / "CloudStorage").glob("GoogleDrive-*/*/obsidian保管庫"))
    else:
        hits = [h for d in "CDEFGHIJ" if Path(f"{d}:/").exists() for h in Path(f"{d}:/").glob("*/obsidian保管庫")]
    if not hits:
        raise SystemExit("保管庫が見つからない＝環境変数 KINJO_VAULT か --proposal で場所を渡す")
    return hits[0]


def flat(s):
    return re.sub(r"[\s「」【】『』()（）!！・&＆]", "", s or "")


def same(a, b):
    if a.get("start") != b.get("start"):
        return False
    fa, fb = flat(a.get("title")), flat(b.get("title"))
    return bool(fa and fb and (fa in fb or fb in fa))


def git(*args, check=True):
    r = subprocess.run(["git", "-C", str(ROOT)] + list(args), capture_output=True, text=True, encoding="utf-8")
    if check and r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} が失敗：{r.stderr.strip()}")
    return r.stdout


def dirty():
    """変更のある追跡ファイル（未追跡の下書きは数えない）"""
    return set(l[3:].strip().strip('"') for l in git("status", "--porcelain", "--untracked-files=no").splitlines() if l.strip())


def show_diff(old, new, name):
    d = list(difflib.unified_diff(old.splitlines(), new.splitlines(), f"a/{name}", f"b/{name}", lineterm="", n=1))
    print("\n".join(d) if d else f"（{name} は変わらない）")


def main():
    ap = argparse.ArgumentParser(description="近所の催しの追加案を kinjo.json へ入れる")
    ap.add_argument("ym", help="YYYY-MM（追加案の月）")
    ap.add_argument("exclude", nargs="*", help="外す番号（例：2 5 や 2,5）")
    ap.add_argument("--dry-run", action="store_true", help="差分を見せるだけ")
    ap.add_argument("--proposal", help="追加案 JSON の場所（既定＝保管庫の 近所の催し追加案_YYYY-MM.json）")
    a = ap.parse_args()
    if not re.fullmatch(r"\d{4}-\d{2}", a.ym):
        raise SystemExit("月は YYYY-MM で")
    y, m = map(int, a.ym.split("-"))
    drop = {int(x) for part in a.exclude for x in re.split(r"[,、\s]+", part) if x.strip()}
    today = dt.date.today()

    pp = Path(a.proposal) if a.proposal else vault() / "10_AI_Archives" / "住まいのしおり" / f"近所の催し追加案_{a.ym}.json"
    if not pp.exists():
        raise SystemExit(f"追加案が無い：{pp}")
    prop = json.loads(pp.read_text(encoding="utf-8"))
    if prop.get("month") != a.ym:
        raise SystemExit(f"追加案の月が違う（{prop.get('month')}）")
    nos = {e.get("no") for e in prop["events"]}
    if drop - nos:
        raise SystemExit(f"追加案に無い番号：{sorted(drop - nos)}（ある番号：{sorted(nos)}）")
    pick = [e for e in prop["events"] if e.get("no") not in drop]

    # 🔴 日時・場所を出典で確かめていない物は載せない（担当ノートの決まり）
    ng = [e for e in pick if e.get("確認") != OK_MARK]
    if ng:
        print("⛔ 止めました：次の件は「要確認」です（日時か場所を出典で確かめていない）。")
        for e in ng:
            print(f"  {e.get('no')}. {e['start']} {e['title']}（時間：{e.get('time') or '空'}／場所：{e.get('place') or '空'}）{e.get('url', '')}")
        print(f"→ 出典で確かめて {pp.name} の time/place を直し \"確認\" を \"{OK_MARK}\" にするか、番号で外して流し直してください。")
        return 2

    old_k = KINJO.read_text(encoding="utf-8")
    kin = json.loads(old_k)
    added, skipped = [], []
    for e in sorted(pick, key=lambda e: e["start"]):
        ev = {k: v for k, v in e.items() if k not in DROP_KEYS}
        if any(same(ev, x) for x in kin["events"] + added):
            skipped.append(ev)
            continue
        added.append(ev)
    if not added:
        print("入れる物がありません（全部外したか、既に kinjo.json にある）。何も変えません。")
        for e in skipped:
            print(f"  既にある：{e['start']} {e['title']}")
        return 0
    # 新しい月の分を日付順にして末尾へ足す（今ある行は動かさない＝差分が小さい。ページでは gen_sites.py が日付順に並べる）
    kin["events"] += added
    kin["checked"] = today.isoformat()
    new_k = json.dumps(kin, ensure_ascii=False, indent=2) + "\n"

    # gen_sites.py：NEWS_COMMON の先頭に1行（期限なし）＋ UPDATED を今日に
    old_g = GEN.read_text(encoding="utf-8")
    line = f'    ("{today.isoformat()}", "近所の催しに{m}月の催し{len(added)}件を追加しました"),\n'
    head = "NEWS_COMMON = [\n"
    if old_g.count(head) != 1:
        raise SystemExit("gen_sites.py の NEWS_COMMON = [ が見つからない（書き方が変わった）")
    new_g = old_g if line in old_g else old_g.replace(head, head + line, 1)
    upd = f'UPDATED = "{today.year}年{today.month}月{today.day}日"'
    new_g, n = re.subn(r'^UPDATED = "[^"]*"', upd, new_g, count=1, flags=re.M)
    if n != 1:
        raise SystemExit("gen_sites.py の UPDATED が見つからない")

    print(f"▶ {a.ym}：追加 {len(added)}件" + (f"・既にある {len(skipped)}件は外した" if skipped else "")
          + (f"・番号で外した {sorted(drop)}" if drop else ""))
    show_diff(old_k, new_k, "_source/kinjo.json")
    show_diff(old_g, new_g, "_source/gen_sites.py")
    if a.dry_run:
        print("（dry-run：何も書いていない・生成もコミットもしていない）")
        return 0

    before = dirty()
    for f in ("_source/kinjo.json", "_source/gen_sites.py"):
        if f in before:
            raise SystemExit(f"{f} に未コミットの変更がある＝混ざるので止めた。先に片づけてから流す")
    for path, text in ((KINJO, new_k), (GEN, new_g)):   # 改行は LF のまま（Python 3.9 でも動く書き方）
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    r = subprocess.run([sys.executable, str(GEN)], cwd=str(ROOT))
    if r.returncode != 0:
        raise SystemExit("gen_sites.py が失敗（kinjo.json・gen_sites.py は書き換え済み＝git diff で見る）")
    files = sorted(dirty() - before)   # 今回の操作で変わった追跡ファイルだけ（下書き・元から変更のある物は入れない）
    if not files:
        raise SystemExit("変わったファイルが無い")
    git("add", "--", *files)
    msg = (f"近所の催し：{m}月の{len(added)}件を追加（kinjo_apply.py）\n\n"
           + "".join(f"- {e['start']} {e['title']}\n" for e in added)
           + f"\nお知らせ欄に1行・UPDATED を {today.isoformat()} に。けんじOK（追加案 {pp.name}）。\n")
    git("commit", "-m", msg)
    print(f"✅ コミット {git('rev-parse', '--short', 'HEAD').strip()}（{len(files)}ファイル）。push はしていない＝リーダーが点検して push")
    return 0


if __name__ == "__main__":
    sys.exit(main())
