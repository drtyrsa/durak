"""Exercise Human through the same inputs it sees at the table."""
from pathlib import Path
import subprocess
import sys

import pytest

from durak.engine.human import HumanEngine, manual
from durak.engine.human_study import compare


def data(stock=12, enemy=6):
    return {'deck_count': stock, 'enemy_count': enemy}


def player(hand, *, without=None):
    engine = HumanEngine(without=without)
    engine.init('AS')
    engine.explain_decisions = True
    engine.deal(hand.split(), data())
    return engine


@pytest.mark.parametrize('without, table, hand, expected', [
    (None, '7C', '8C 9C', '9C'),
    ('deny_rank', '7C', '8C 9C', '8C'),
    (None, '8H TH 7C', '8C 9C', '8C'),  # Eights already playable.
    (None, '7C', '8C JC', '8C'),          # Three steps is too expensive.
    (None, '7C', '8C 9S', '8C'),          # Never trump to deny a rank.
    (None, '7C', '8C 9C TC', '8C'),       # Both shortlisted covers open a known rank.
])
def test_remembered_rank(without, table, hand, expected):
    engine = player(hand, without=without)
    pickup = ['8D', '9D', '8H'] if 'TC' in hand else ['8D']
    engine.give_more(pickup, data(enemy=1))
    engine.deal([], data())
    assert engine.respond(table.split(), data()) == expected
    assert engine.last_decision['chosen'] == [expected]


def test_pickup_memory_and_missing_last_reply():
    engine = player('6C 7D QS')
    assert engine.give_more(['6H', 'TS', '6D'], data(enemy=2)) == '6C'
    assert tuple(map(str, engine.remembered)) == ('TS', '6C')
    engine.deal([], data())
    assert engine.move([], data()) == '7D'
    # Their last cover isn't sent before the refill. TS might have been spent.
    engine.deal([], data())
    assert tuple(map(str, engine.remembered)) == ('6C',)
    engine.respond(['6C'], data())
    assert not engine.remembered
    engine.init('TD')
    assert engine.trumped_suit is None and not engine.remembered and not engine._cards


def test_knows_who_drew_bottom_once():
    engine = player('6C')
    engine.deal([], data(stock=0))
    assert tuple(map(str, engine.remembered)) == ('AS',)
    engine.respond(['AS'], data(stock=0))
    engine.deal(['AS'], data(stock=0))
    assert not engine.remembered
    engine = player('6C')
    engine.deal(['AS'], data(stock=0))
    assert not engine.remembered


def test_probe_a_previously_trumped_suit_until_they_cover_it_naturally():
    engine = player('6H 7C 8D 8H')
    engine.move(['6C', '9S'], data())
    assert engine.trumped_suit == 'C'
    engine.give_more(['6C', '9S', '6H'], data(enemy=1))
    assert engine.trumped_suit == 'C'
    engine.deal(['6D'], data())
    assert engine.move([], data()) == '7C'
    engine.move(['7C', 'KC'], data())
    assert engine.trumped_suit is None


def test_plain_pair_and_two_card_finish():
    assert player('6H 7C 7D').move([], data()) == '7C'
    assert player('6H AS').move([], data(stock=0)) == 'AS'


@pytest.mark.parametrize('stock, enemy, hand, discarded, without, expected', [
    (0, 2, 'QS AS', ['JC', 'KH', 'JH', 'AH'], None, 'AS'),
    (0, 2, 'QS AS', ['JC', 'KH', 'JH', 'AH'], 'plain_ace_finish', 'QS'),
    (0, 2, 'QS AS', ['JC', 'KH'], None, 'QS'),
    (0, 1, 'QS AS', ['JH', 'AH'], None, 'QS'),
    (0, 3, 'QS AS', ['JH', 'AH'], None, 'QS'),
    (2, 2, 'QS AS', ['JH', 'AH'], None, 'QS'),
    (0, 2, 'QS AD', ['JH', 'AH'], None, 'QS'),
    (0, 2, 'QS KS', ['JH', 'AH'], None, 'QS'),
    (0, 2, 'JS QS AS', ['JH', 'AH'], None, 'JS'),
])
def test_plain_ace_finish(stock, enemy, hand, discarded, without, expected):
    engine = HumanEngine(without=without)
    engine.init('7H')
    state = data(stock, enemy)
    engine.deal(hand.split(), {**state, 'discarded': discarded})
    assert engine.move([], state) == expected


def test_only_a_discarded_trump_ace_counts_and_new_game_resets_memory():
    engine = HumanEngine()
    state = data(0, 2)
    engine.init('7H')
    engine.deal(['QS', 'AS'], {**state, 'discarded': []})
    engine.give_more(['JH', 'AH', 'JD'], data(0, 3))
    engine.deal([], {**state, 'discarded': []})
    assert engine.move([], state) == 'QS'

    engine.deal(['QS'], {**state, 'discarded': ['8H', 'AH']})
    engine.deal([], {**state, 'discarded': ['8H', 'AH', '6C', '7C']})
    assert engine.move([], state) == 'AS'

    engine.init('7H')
    engine.deal(['QS', 'AS'], {**state, 'discarded': []})
    assert engine.move([], state) == 'QS'


def test_bottom_draw_and_voluntary_pickup():
    for stock, expected in [(2, 'KD'), (3, '')]:
        assert player('KD TH AH 9S JS').move(['QH', 'KH'], data(stock, 5)) == expected
    for stock, expected in [(6, ''), (5, 'QS')]:
        assert player('7H QS').respond(['QC'], data(stock)) == expected
    assert player('7H QS AS').respond(['QC'], data()) == 'QS'


def test_throw_in_limit_and_empty_hand_finish():
    for enemy, stock, expected in [(1, 0, ''), (2, 0, '9H'), (3, 0, '9H 9S'), (3, 4, '9H')]:
        assert player('9H 9S').give_more(['9C'], data(stock, enemy)) == expected


def test_manual_export_and_protocol():
    cmd = [sys.executable, '-m', 'durak.engine.human']
    published = Path(__file__).resolve().parents[2] / 'docs' / 'human.txt'
    guide = subprocess.run(cmd + ['--manual'], capture_output=True, text=True, check=True)
    assert guide.stdout == published.read_text() == manual() + '\n'
    engine = player('8C 9C')
    engine.respond(['7C'], data())
    assert engine.last_decision['reason'] in ' '.join(guide.stdout.split())
    # Manual and protocol share an entry point. Each engine command gets one line.
    result = subprocess.run(cmd, input='init AS\ndeal 8C 9C ## {"deck_count":24}\n'
                            'respond 7C ## {"deck_count":24,"enemy_count":5}\ngame_end\n',
                            capture_output=True, text=True, check=True)
    assert result.stdout == 'ok\nok\n8C\n'


def test_rule_study_reuses_deals_and_both_seats():
    result = compare('deny_rank', pairs=2, seed=8, opponent='dummy')
    assert result['games_per_version'] == 4
    for label in ['with_rule', 'without_rule']:
        assert sum(result[label].values()) == 4
    assert result['better_results'] + result['worse_results'] + result['same_results'] == 4
    assert result['games_with_different_moves'] <= result['rule_used']
    score = lambda totals: totals['wins'] + totals['draws'] / 2
    assert result['paired_score_gain']['score'] == (
        score(result['with_rule']) - score(result['without_rule'])) / 4
