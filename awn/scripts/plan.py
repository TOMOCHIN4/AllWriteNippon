"""①の設計図を検査し、枠ごとに継承済みの能力要求を返す。"""
import csv
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if HERE.name == 'scripts':  # 配布フォルダ内で完結させる
    FIRST = ROOT / 'references'
    AXIS_FILE = FIRST / '能力.tsv'
else:
    FIRST = ROOT / '①'
    AXIS_FILE = ROOT.parent / '基礎能力/128軸/共通基礎能力.tsv'


def _rows(path):
    with path.open(encoding='utf-8', newline='') as stream:
        yield from csv.DictReader(stream, delimiter='\t')


_axes = list(_rows(AXIS_FILE))
AXES = tuple(r['軸ID'] for r in _axes)
NAMES = {r['軸ID']: r['能力名'] for r in _axes}
if len(AXES) != 128 or set(AXES) != {f'AX{i:03d}' for i in range(1, 131) if i not in (41, 48)}:
    raise ValueError('共通基礎能力の軸IDに過不足')
TYPES = {(r['所属'], r['タイプ']) for r in _rows(FIRST / 'タイプ.tsv')}
FLAGS = {r['条件'] for r in _rows(FIRST / '前提.tsv')}
# ②には辞書の本文を渡さず、任意の参照先の存在だけを検査する。
with (HERE / '参照ID.tsv').open(encoding='utf-8') as source:
    TACTICS, FORMS, COMBOS = [set(row) for row in csv.reader(source, delimiter='\t')]


def _check(ok, where):
    if not ok:
        raise ValueError(where)


def _fields(obj, where, required, optional=''):
    _check(isinstance(obj, dict), f'{where} はオブジェクト')
    keys = set(required.split())
    missing = keys - obj.keys()
    extra = obj.keys() - keys - set(optional.split())
    _check(not missing, f'{where} 必須項目がない {missing}')
    _check(not extra, f'{where} 未知の項目 {extra}')


def _text(value, where):
    _check(isinstance(value, str) and value.strip(), f'{where} は空でない文字列')


def _array(value, where):
    _check(isinstance(value, list), f'{where} は配列')
    return value


def _strings(values, where):
    for i, value in enumerate(_array(values, where)):
        _text(value, f'{where}[{i}]')


def _ref(value, registry, where):
    _check(value is None or isinstance(value, str) and value in registry,
           f'{where} 参照ID {value!r}')


def _inherit(node, key, parent):
    result = parent.copy()
    used = set()

    def claim(axis, where):
        _check(isinstance(axis, str) and axis in AXES, f'{where} 未知の軸 {axis!r}')
        _check(axis not in used, f'{where} 軸の重複 {axis}')
        used.add(axis)

    for axis in _array(node.get('適用外', []), f'{key}.適用外'):
        claim(axis, f'{key}.適用外')
        result.pop(axis, None)
    for i, req in enumerate(_array(node.get('能力要求', []), f'{key}.能力要求')):
        where = f'{key}.能力要求[{i}]'
        _fields(req, where, '軸 希望値 重要度')
        axis, h, w = req['軸'], req['希望値'], req['重要度']
        claim(axis, where)
        _check(type(h) is int and -1 <= h <= 3, f'{where}.希望値')
        _check(type(w) is int and 1 <= w <= 10, f'{where}.重要度')
        result[axis] = (h, w, key)
    return result


def _strategy(node, key):
    for name in ('語り口', '感情の推移', 'リズム'):
        if name in node:
            _text(node[name], f'{key}.{name}')
    if '読み手の変化' in node:
        change = node['読み手の変化']
        _fields(change, f'{key}.読み手の変化', '開始時 終了時')
        for k, value in change.items():
            _text(value, f'{key}.読み手の変化.{k}')
    for i, tactic in enumerate(_array(node.get('戦術', []), f'{key}.戦術')):
        where = f'{key}.戦術[{i}]'
        _fields(tactic, where, '狙い 理由', '参照ID')
        _ref(tactic.get('参照ID'), TACTICS, where)
        _text(tactic['狙い'], f'{where}.狙い')
        _text(tactic['理由'], f'{where}.理由')
    if 'フォーメーション' in node:
        form = node['フォーメーション']
        where = f'{key}.フォーメーション'
        _fields(form, where, '配置意図', '参照ID')
        _text(form['配置意図'], f'{where}.配置意図')
        _strings(form.get('参照ID', []), f'{where}.参照ID')
        for value in form.get('参照ID', []):
            _ref(value, FORMS, where)


def _slot(slot, path, parent):
    key = slot['枠ID']
    count = slot['起用見込み']
    _fields(count, f'{key}.起用見込み', '最小 最大')
    _check(all(type(n) is int for n in count.values())
           and 0 <= count['最小'] <= count['最大'], f'{key}.起用見込み')
    types = slot.get('希望タイプ', [])
    for pair in _array(types, f'{key}.希望タイプ'):
        _strings(pair, f'{key}.希望タイプ')
        _check(tuple(pair) in TYPES, f'{key}.希望タイプ {pair!r}')
    flags = slot.get('成立条件', {})
    _check(isinstance(flags, dict), f'{key}.成立条件')
    for flag, status in flags.items():
        _check(flag in FLAGS and status in ('成立', '不成立', '未確定'), f'{key}.成立条件.{flag}')
    links = slot.get('連携先', [])
    _strings(links, f'{key}.連携先')
    _check(len(set(links)) == len(links), f'{key}.連携先の重複')
    demands = _inherit(slot, key, parent)
    _check(demands, f'{key} 継承後の能力要求が空')
    return {'枠ID': key, '構造経路': path.copy(), '役割': slot['役割'], '起用見込み': count,
            '連携先': links, '連携参照': [], '希望タイプ': types, '成立条件': flags, '要求': demands}


def _resolve(rows, paths, structures, relations):
    # 前方参照も許すため、枠の列挙後に一括で検査する。
    slots = {row['枠ID'] for row in rows}
    by_target = {}
    seen = set()
    for index, (owner, item) in enumerate(relations):
        where = f'{owner or "階層間連携"} 連携[{index}]'
        _fields(item, where, '関係 構成要素 適用範囲', '参照ID')
        _ref(item.get('参照ID'), COMBOS, where)
        _text(item['関係'], f'{where}.関係')
        scope = item['適用範囲']
        _text(scope, f'{where}.適用範囲')
        _check(scope in structures and (owner is None or owner in paths[scope]),
               f'{where}.適用範囲 {scope}')
        roles = item['構成要素']
        _check(isinstance(roles, dict) and len(roles) >= 2, f'{where}.構成要素')
        for role, target in roles.items():
            _text(role, f'{where}.役名')
            _text(target, f'{where}.{role}')
            _check(target in paths and scope in paths[target], f'{where} 範囲外 {target}')
        _check(len(set(roles.values())) == len(roles), f'{where} 対象IDの重複')
        signature = (scope, item['関係'], frozenset(roles.items()))
        _check(signature not in seen, f'{where} 連携の重複')
        seen.add(signature)
        for target in roles.values():
            by_target.setdefault(target, []).append(index)
    for row in rows:
        key = row['枠ID']
        for other in row['連携先']:
            _check(other != key and other in slots, f'{key}.連携先 {other}')
        indices = {i for target in [*row['構造経路'], key] for i in by_target.get(target, ())}
        row['連携参照'] = [{'参照ID': None, **relations[i][1]} for i in sorted(indices)]


def compile_plan(data):
    """確認は空配列、設計は各構造の自枠を子孫より先に返す。"""
    _check(isinstance(data, dict), '設計図はオブジェクト')
    if data.get('状態') == '確認':
        _fields(data, '確認', '状態 質問')
        _strings(data['質問'], '質問')
        _check(data['質問'], '質問が空')
        return []
    _check(data.get('状態') == '設計', '状態')
    _fields(data, '設計', '状態 依頼認識 全体', '階層間連携')
    request = data['依頼認識']
    _fields(request, '依頼認識', '誰が 誰に 何を 望む変化', '指定事項')
    for name in ('誰が', '誰に', '何を', '望む変化'):
        _text(request[name], f'依頼認識.{name}')
    _strings(request.get('指定事項', []), '依頼認識.指定事項')

    paths, structures, rows, relations = {}, set(), [], []

    def register(obj, name, where, path):
        key = obj[name]
        _check(isinstance(key, str) and re.fullmatch(r'[A-Za-z0-9_-]+', key), f'{where}.{name}')
        _check(key not in paths, f'{where} ID重複 {key}')
        _text(obj['役割'], f'{key}.役割')
        paths[key] = path + [key]
        return key

    def visit(node, path, level, parent, branch, where):
        core = 'ID 階層 役割 伝える内容'
        options = ('下位構造 展開 戦術 フォーメーション 読み手の変化 語り口 感情の推移 '
                   'リズム コンビネーション 能力要求 適用外 選手要求')
        _fields(node, where, core + (' 条件' if branch else ''), options)
        key = register(node, 'ID', where, path)
        structures.add(key)
        depth = node['階層']
        _check(isinstance(depth, str) and re.fullmatch(r'L[1-5]', depth), f'{key}.階層')
        n = int(depth[1])
        _check(n == 1 if not path else n > level, f'{key}.階層 {depth}')
        if n <= 2:
            for field in ('戦術', 'フォーメーション'):
                _check(field in node, f'{key}.{field}')
            _check(node['戦術'], f'{key}.戦術が空')
        if n == 1:
            for field in ('読み手の変化', '語り口', '感情の推移', 'リズム'):
                _check(field in node, f'{key}.{field}')
        if branch:
            _text(node['条件'], f'{key}.条件')
        _strings(node['伝える内容'], f'{key}.伝える内容')
        _strategy(node, key)
        demands = _inherit(node, key, parent)
        combos = _array(node.get('コンビネーション', []), f'{key}.コンビネーション')
        relations.extend((key, item) for item in combos)
        for i, slot in enumerate(_array(node.get('選手要求', []), f'{key}.選手要求')):
            loc = f'{key}.選手要求[{i}]'
            _fields(slot, loc, '枠ID 役割 起用見込み', '能力要求 適用外 希望タイプ 成立条件 連携先')
            register(slot, '枠ID', loc, paths[key])
            rows.append(_slot(slot, paths[key], demands))
        children = _array(node.get('下位構造', []), f'{key}.下位構造')
        if children or '展開' in node:
            _check(node.get('展開') in ('順序', '分岐', '並列'), f'{key}.展開')
        for i, child in enumerate(children):
            visit(child, paths[key], n, demands, node['展開'] == '分岐', f'{key}.下位構造[{i}]')

    visit(data['全体'], [], 0, {}, False, '全体')
    relations.extend((None, item) for item in _array(data.get('階層間連携', []), '階層間連携'))
    _resolve(rows, paths, structures, relations)
    return rows
