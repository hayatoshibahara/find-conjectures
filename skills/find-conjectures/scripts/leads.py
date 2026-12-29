#!/usr/bin/env python3
"""手がかり（leads.jsonl）の点検、名前を隠した採点用ファイル作り、採点の集計。標準ライブラリだけで動く。

  python3 leads.py check  leads.jsonl
  python3 leads.py blind  leads.jsonl --out to-grade.jsonl --key key.json
  python3 leads.py merge  leads.jsonl key.json grades-1.jsonl grades-2.jsonl --out ranked.md
"""
import argparse
import json
import random
import statistics
import sys

STATUS = ("記録", "残す", "捨てる", "保留")
NOVELTY = ("既知", "既知の変種", "既知の仲間", "新しい型", "未確認")
LEVEL = ("低", "中", "高")


def fail(msg):
    sys.exit(f"エラー: {msg}")


def read_jsonl(path):
    rows = []
    try:
        with open(path, encoding="utf-8-sig") as f:
            for n, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as e:
                    fail(f"{path} の {n} 行目が JSON として読めません（{e.msg}）")
                if not isinstance(row, dict):
                    fail(f"{path} の {n} 行目が {{ }} の形ではありません")
                rows.append(row)
    except FileNotFoundError:
        fail(f"{path} が見つかりません")
    return rows


def problems(leads):
    out, seen = [], set()
    for i, r in enumerate(leads, 1):
        name = r.get("id") or f"{i}件目"
        if not r.get("id"):
            out.append(f"{name}: id がありません")
        elif r["id"] in seen:
            out.append(f"{name}: id が重複しています")
        seen.add(r.get("id"))
        if not str(r.get("claim") or "").strip():
            out.append(f"{name}: claim がありません")
        if not isinstance(r.get("evidence"), list) or not r["evidence"]:
            out.append(f"{name}: evidence は1つ以上のリストにしてください")
        if r.get("status") not in STATUS:
            out.append(f"{name}: status は {'、'.join(STATUS)} のどれかにしてください")
        if r.get("novelty") not in NOVELTY:
            out.append(f"{name}: novelty は {'、'.join(NOVELTY)} のどれかにしてください")
        if r.get("status") in ("残す", "捨てる", "保留") and not str(r.get("reason") or "").strip():
            out.append(f"{name}: {r['status']} の理由（reason）がありません")
        # 意外さは、想定リストを作ったときだけつける
        s = r.get("surprise")
        if s is not None and (isinstance(s, bool) or not isinstance(s, int) or not 0 <= s <= 3):
            out.append(f"{name}: surprise は0から3の整数にしてください")
        if s == 0 and not isinstance(s, bool) and not str(r.get("near") or "").strip():
            out.append(f"{name}: surprise が0なら、同じだった想定の番号を near に書いてください")
    return out


def load_leads(path):
    leads = read_jsonl(path)
    bad = problems(leads)
    if bad:
        fail("先に次を直してください\n  " + "\n  ".join(bad))
    return leads


def cmd_check(a):
    leads = read_jsonl(a.leads)
    bad = problems(leads)
    print(f"手がかり {len(leads)} 件: " + "、".join(
        f"{s} {sum(r.get('status') == s for r in leads)}" for s in STATUS))
    if bad:
        print("直すところ:\n  " + "\n  ".join(bad))
        sys.exit(1)
    print("形はそろっています")


def cmd_blind(a):
    kept = [r for r in load_leads(a.leads) if r["status"] == "残す"]
    if not kept:
        fail("status が「残す」の手がかりがありません")
    random.Random(a.seed).shuffle(kept)
    key = {}
    with open(a.out, "w", encoding="utf-8") as f:
        for i, r in enumerate(kept, 1):
            gid = f"G{i:02d}"
            key[gid] = r["id"]
            # 見つけた役、元の番号、疑った役の感想は渡さない
            f.write(json.dumps({"gid": gid, "claim": r["claim"], "evidence": r["evidence"],
                                "other_explanations": r.get("other_explanations", []),
                                "novelty": r["novelty"]}, ensure_ascii=False) + "\n")
    with open(a.key, "w", encoding="utf-8") as f:
        json.dump(key, f, ensure_ascii=False, indent=1)
    print(f"{len(kept)} 件を {a.out} に書きました。{a.key} は採点する役に渡さないでください")


def cmd_merge(a):
    leads = {r["id"]: r for r in load_leads(a.leads)}
    try:
        with open(a.key, encoding="utf-8") as f:
            key = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        fail(f"{a.key} が読めません")
    got = {g: [] for g in key}
    for path in a.grades:
        seen = set()
        for r in read_jsonl(path):
            g, v = r.get("gid"), r.get("importance")
            if g not in key:
                fail(f"{path}: {g} は採点の一覧にありません")
            if g in seen:
                fail(f"{path}: {g} が2回出てきます")
            seen.add(g)
            if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 5:
                fail(f"{path}: {g} の importance は1から5の整数にしてください")
            for k in ("confidence", "testability"):
                if r.get(k) not in LEVEL:
                    fail(f"{path}: {g} の {k} は 低、中、高 のどれかにしてください")
            got[g].append(r)
        if missing := sorted(set(key) - seen):
            fail(f"{path}: {'、'.join(missing)} の採点がありません")
    rows = []
    for g, rs in got.items():
        if key[g] not in leads:
            fail(f"{key[g]} が {a.leads} にありません")
        imp = [r["importance"] for r in rs]
        # 低、中、高は、割れたら控えめなほうを採る
        low = {k: min((r[k] for r in rs), key=LEVEL.index) for k in ("confidence", "testability")}
        why = [str(r.get("why") or "理由なし").replace("|", "／").replace("\n", " ") for r in rs]
        rows.append((statistics.mean(imp), low, imp, leads[key[g]], why))
    rows.sort(key=lambda r: (-r[0], -LEVEL.index(r[1]["confidence"]), -LEVEL.index(r[1]["testability"])))
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("| 順 | id | 主張 | 重要さ | 確からしさ | 新しさ | 確かめやすさ | メモ |\n|---|---|---|---|---|---|---|---|\n")
        for n, (m, low, imp, r, why) in enumerate(rows, 1):
            note = ("点が割れた: " + " ／ ".join(why)) if max(imp) - min(imp) >= 2 else ""
            claim = r["claim"].replace("|", "／").replace("\n", " ")
            f.write(f"| {n} | {r['id']} | {claim} | {m:.1f}（{'、'.join(map(str, imp))}） | "
                    f"{low['confidence']} | {r['novelty']} | {low['testability']} | {note} |\n")
    print(f"{len(rows)} 件を {a.out} に並べました")
    if len(a.grades) < 2:
        print("注意: 採点が1回だけです。2回以上つけると、ぶれに気づけます")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    c = s.add_parser("check"); c.add_argument("leads"); c.set_defaults(f=cmd_check)
    c = s.add_parser("blind"); c.add_argument("leads"); c.add_argument("--out", required=True)
    c.add_argument("--key", required=True); c.add_argument("--seed", type=int, default=0); c.set_defaults(f=cmd_blind)
    c = s.add_parser("merge"); c.add_argument("leads"); c.add_argument("key"); c.add_argument("grades", nargs="+")
    c.add_argument("--out", required=True); c.set_defaults(f=cmd_merge)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
