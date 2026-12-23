"""128軸版②。標準出力には③への結果だけを出す。"""
import argparse
import csv
import json
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path

from catalog import load_catalog, read_json, validate
from plan import NAMES, compile_plan


# 行は希望値、列は能力値。どちらも -1, 0, 1, 2, 3 の順。
MATCH = (
    (3, 0, 0, 0, 0),
    (0, 3, 2, 1, 0),
    (0, 0, 3, 2, 1),
    (0, 0, 2, 3, 2),
    (0, 0, 1, 2, 3),
)


def similarity(h, v):
    return MATCH[h + 1][v + 1]


def direction(h, v):
    if h == v:
        return '一致'
    if not v:
        return '能力が中立'
    if not h:
        return '中立を希望'
    return '逆方向' if -1 in (h, v) else '同方向・強さ違い'


def display(value):
    return float(round(value, 2))


def candidate(p, needs, score, pending):
    out = {k: p[k] for k in ('id', '候補', 'タイプ', '前提', '特技', '注意')}
    out.update(適合点=display(score), 要確認=pending, 一致軸=[], 相違軸=[])
    for axis, (h, _, _) in needs.items():
        v = p['能力'][axis]
        out['一致軸' if h == v else '相違軸'].append(
            dict(軸=axis, 希望値=h, 能力値=v, 判定=direction(h, v)))
    return out


def role_axes(slot):
    needs = slot['要求']
    active = {a for a, (h, _, _) in needs.items() if h}
    return {a for a in active if needs[a][2] == slot['枠ID']} or active


def requirements(slot):
    return [dict(軸=a, 能力名=NAMES[a], 希望値=h, 重要度=w, 指定元=src)
            for a, (h, w, src) in slot['要求'].items()]


def rank(slot, players, limit, trace):
    needs = slot['要求']
    result = {k: slot[k] for k in ('枠ID', '構造経路', '役割', '起用見込み', '連携先', '連携参照', '希望タイプ', '成立条件')}
    result.update(要求=requirements(slot), 推薦=[], 保留=[])
    role = role_axes(slot)
    audit = None
    if trace is not None:
        audit = dict(枠ID=slot['枠ID'], 役割判定軸=sorted(role), 要求=requirements(slot),
                     件数={}, 選手=[], 同点境界=[])
        trace.append(audit)
    if not slot['起用見込み']['最大'] or not role:
        result['判定'] = '中立指定のみ' if slot['起用見込み']['最大'] else '起用なし'
        if audit is not None:
            audit['判定'] = result['判定']
        return result

    buckets = {'推薦': [], '保留': []}
    flags = slot['成立条件']
    denominator = 3 * sum(w for _, w, _ in needs.values())
    for p in players:
        values = p['能力']
        failed = [f for f in p['前提'] if flags.get(f) == '不成立']
        pending = [f for f in p['前提'] if flags.get(f, '未確定') == '未確定']
        record = {}
        if audit is not None:
            record = dict(id=p['id'], 不成立=failed, 未確定=pending)
            audit['選手'].append(record)
        if failed:
            record['判定'] = '前提不成立'
            continue
        if not any(similarity(needs[a][0], values[a]) for a in role):
            record['判定'] = '同方向なし'
            if audit is not None:
                record['役割判定'] = {a: direction(needs[a][0], values[a]) for a in sorted(role)}
            continue

        total = 0
        parts = []
        for a, (h, w, _) in needs.items():
            v = values[a]
            contribution = similarity(h, v) * w
            total += contribution
            if audit is not None:
                parts.append(dict(軸=a, 能力値=v, 判定=direction(h, v),
                                  寄与点=str(Fraction(contribution * 100, denominator))))
        score = Fraction(total * 100, denominator)
        match = any(pair in slot['希望タイプ'] for pair in p['タイプ'])
        group = '保留' if pending else '推薦'
        key = (-score, not match, p['id'])
        buckets[group].append((key, p, pending, record))
        if audit is not None:
            record.update(判定=group, タイプ一致=match, 適合点=str(score), 内訳=parts)

    remaining = limit
    for name, pool in buckets.items():
        pool.sort(key=lambda entry: entry[0])
        # 同点は分数の適合点だけで判定する。タイプとIDは表示順にのみ使う。
        base = min(remaining, len(pool))
        end = base
        while 0 < end < len(pool) and pool[end][0][0] == pool[base - 1][0][0]:
            end += 1
        for index, (key, p, pending, record) in enumerate(pool):
            if index == 0 or key[0] != pool[index-1][0][0]:
                place = index + 1
            if audit is not None:
                record.update(表示=index < end)
                if name == '推薦':
                    record['順位'] = place
            if index < end:
                item = candidate(p, needs, -key[0], pending)
                if name == '推薦':
                    item['順位'] = place
                result[name].append(item)
        if audit is not None and end > base:
            audit['同点境界'].append(dict(区分=name, 基準末尾=pool[base - 1][0][2],
                                       適合点=str(-pool[base - 1][0][0]),
                                       追加ID=[entry[0][2] for entry in pool[base:end]]))
        remaining -= base
    result['判定'] = '推薦あり' if result['推薦'] else '保留のみ' if result['保留'] else '該当なし'
    if audit is not None:
        audit['判定'] = result['判定']
        audit['件数'] = dict(Counter(r['判定'] for r in audit['選手']))
    return result


def run(data, players=None, limit=3, *, check_plan=False, trace=None):
    if type(limit) is not int or limit < 1:
        raise ValueError('推薦数には正整数が必要です')
    slots = compile_plan(data)
    if data['状態'] == '確認':
        return data
    if check_plan:
        return dict(状態='設計照合', 枠数=len(slots), 枠=[
            {**s, '役割判定軸': sorted(role_axes(s)), '要求': requirements(s)} for s in slots])
    if players is not None:
        validate(players)
    elif any(s['起用見込み']['最大'] and role_axes(s) for s in slots):
        players = load_catalog()
    rows = [rank(slot, players, limit, trace) for slot in slots]
    ids = [r['枠ID'] for r in rows]
    if ids != [s['枠ID'] for s in slots] or len(set(ids)) != len(slots):
        raise ValueError('枠IDの順序、件数、重複を確認してください')
    return dict(状態='成功', 枠数=len(rows), 結果=rows)


def format_output(result):
    """③向けのJSONは枠と各候補の直前だけで改行する。"""
    if result['状態'] != '成功':
        return json.dumps(result, ensure_ascii=False, indent=2)

    def compact(value):
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'))

    def record(obj):
        fields = []
        for key, value in obj.items():
            if key in ('結果', '推薦', '保留'):
                items = (record(item) if key == '結果' else compact(item) for item in value)
                text = '[' + ','.join('\n' + item for item in items) + ']'
            else:
                text = compact(value)
            fields.append(compact(key) + ':' + text)
        return '{' + ','.join(fields) + '}'

    return record(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', nargs='?', default='-', help='設計図のJSON。省略時は標準入力')
    parser.add_argument('--limit', type=int, default=3, help='各枠の基準人数。境界の同点者は全員表示')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--check-plan', action='store_true', help='採点前に継承後の要求だけを照合')
    modes.add_argument('--trace', type=Path, help='開発者用の検査記録を新規保存するパス')
    args = parser.parse_args()
    try:
        if args.input == '-':
            data = read_json(sys.stdin)
        else:
            with open(args.input, encoding='utf-8') as source:
                data = read_json(source)
        trace = [] if args.trace else None
        result = run(data, limit=args.limit, trace=trace, check_plan=args.check_plan)
        if args.trace:
            with args.trace.open('x', encoding='utf-8') as dest:
                json.dump(trace, dest, ensure_ascii=False, separators=(',',':'))
        print(format_output(result))
    except (ValueError, OSError, RecursionError, csv.Error) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
