"""名鑑の形式検査と、正式名鑑の採点原票との照合。"""
import json
from pathlib import Path

from plan import AXES, TYPES, FLAGS

UNIT = Path(__file__).resolve().parent.parent
FIELDS = {'id', '候補', 'タイプ', '前提', '能力', '注意', '特技'}
KEYS = set(AXES)


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'JSONキーの重複 {key!r}')
        result[key] = value
    return result


def _invalid_constant(token):
    raise ValueError(f'JSONで扱えない数値 {token}')


def read_json(stream):
    return json.load(stream, object_pairs_hook=_object, parse_constant=_invalid_constant)


def check_specialties(pid, values):
    if (not isinstance(values, list) or len(values) > 3
            or not all(isinstance(s, str) and s and s == s.strip()
                       and not any(c in s for c in '\t\r\n') for s in values)
            or len(set(values)) != len(values)):
        raise ValueError(f'{pid} 特技は重複のない短文を0〜3個')


def validate(players):
    """試験用も含め、一人ごとに全軸の採点を求める。"""
    if not isinstance(players, list) or not players:
        raise ValueError('名鑑には空でない配列が必要')
    ids = set()
    for i, p in enumerate(players):
        if not isinstance(p, dict) or p.keys() != FIELDS:
            raise ValueError(f'名鑑[{i}] 登録項目の過不足')
        pid = p['id']
        if not isinstance(pid, str) or not pid.strip() or pid in ids:
            raise ValueError(f'名鑑[{i}] idの不正または重複 {pid!r}')
        ids.add(pid)
        if not isinstance(p['候補'], str) or not p['候補'].strip():
            raise ValueError(f'{pid} 候補が不正')
        if not isinstance(p['注意'], str):
            raise ValueError(f'{pid} 注意は文字列が必要')
        check_specialties(pid, p['特技'])
        types = p['タイプ']
        if not isinstance(types, list) or not types:
            raise ValueError(f'{pid} タイプの配列が必要')
        seen = set()
        for pair in types:
            if (not isinstance(pair, list) or len(pair) != 2
                    or not all(isinstance(s, str) for s in pair)
                    or tuple(pair) not in TYPES or tuple(pair) in seen):
                raise ValueError(f'{pid} タイプの不正または重複 {pair!r}')
            seen.add(tuple(pair))
        flags = p['前提']
        if (not isinstance(flags, list)
                or not all(isinstance(s, str) and s in FLAGS for s in flags)
                or len(flags) != len(set(flags))):
            raise ValueError(f'{pid} 前提の不正または重複 {flags!r}')
        scores = p['能力']
        if not isinstance(scores, dict):
            raise ValueError(f'{pid} 能力はオブジェクトが必要')
        if scores.keys() != KEYS:
            raise ValueError(f'{pid} 能力の軸に過不足 {scores.keys() ^ KEYS}')
        for key, value in scores.items():
            if type(value) is not int or not -1 <= value <= 3:
                raise ValueError(f'{pid} 能力[{key}] の不正または未評価 {value!r}')
        if not any(scores.values()):
            raise ValueError(f'{pid} 全軸0。登録単位と採点を再確認してください')


def join_scores(roster, scores):
    """IDと候補の両方を照合してから、原票を変更せずに結合する。"""
    if not isinstance(roster, list) or not isinstance(scores, dict):
        raise ValueError('名鑑は配列、採点はIDをキーにしたオブジェクト')
    players = []
    for p in roster:
        if not isinstance(p, dict) or p.keys() != FIELDS - {'能力'} or not isinstance(p['id'], str):
            raise ValueError('工程Dの未採点名鑑が必要です')
        pid = p['id']
        row = scores.get(pid)
        if (not isinstance(row, dict) or row.keys() != {'候補', '能力'}
                or row['候補'] != p['候補']):
            raise ValueError(f'{pid} 未採点、候補名の不一致または採点項目の過不足')
        players.append({**p, '能力': row['能力']})
    validate(players)
    if len(scores) != len(players):
        raise ValueError('採点に名鑑外のIDがあります')
    return players


def load_catalog():
    path = UNIT / '採点.json'
    if not path.exists():
        raise ValueError('未採点です。工程Fの採点.jsonが必要です。設計の照合には --check-plan を使えます')
    with path.open(encoding='utf-8') as stream:
        scores = read_json(stream)
    with (UNIT / '名鑑.json').open(encoding='utf-8') as stream:
        roster = read_json(stream)
    if not isinstance(roster, list) or len(roster) != 2102:
        raise ValueError('見直し後の名鑑の人数と一致しません')
    return join_scores(roster, scores)
