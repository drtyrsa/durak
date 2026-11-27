"""Measure one Human rule by replaying the same deals and seats with and without it."""
import argparse
from collections import Counter
import json
from statistics import mean

from durak.engine.human import HumanEngine, OPTIONAL_RULES
from durak.engine.matchup import ENGINES, play_game
from durak.matchstats import mean_with_interval


class ObservedHuman(HumanEngine):
    """Study instrumentation. The engine never reads this history to choose a move."""

    def init(self, trump):
        self.actions = []
        self.used = Counter()
        self.explain_decisions = True
        return super().init(trump)

    def _choose(self, phase, table, options, data):
        cards = super()._choose(phase, table, options, data)
        self.actions.append((phase, cards))
        self.used[self.last_decision['rule']] += 1
        return cards


def compare(rule, pairs, seed, opponent):
    if pairs < 1:
        raise ValueError('pairs must be positive')
    outcomes = {'with_rule': Counter(), 'without_rule': Counter()}
    deltas = []
    better = worse = changed = uses = 0
    for deal_seed in range(seed, seed + pairs):
        seat_deltas = []
        for seat in range(2):
            scores, actions = [], []
            for label, omitted in [('with_rule', None), ('without_rule', rule)]:
                human = ObservedHuman(without=omitted)
                rival = ENGINES[opponent]()
                players = (rival, human) if seat else (human, rival)
                winner = play_game(*players, deal_seed)
                score = 0.5 if winner is None else float(winner == seat)
                outcomes[label][{1: 'wins', 0.5: 'draws', 0: 'losses'}[score]] += 1
                scores.append(score)
                actions.append(human.actions)
                if omitted is None:
                    uses += human.used[rule]
            delta = scores[0] - scores[1]
            seat_deltas.append(delta)
            better += delta > 0
            worse += delta < 0
            changed += actions[0] != actions[1]
        deltas.append(mean(seat_deltas))
    games = 2 * pairs
    totals = {label: {key: counts[key] for key in ('wins', 'draws', 'losses')}
              for label, counts in outcomes.items()}
    return {'rule': rule, 'opponent': opponent, 'first_seed': seed,
            'deals': pairs, 'games_per_version': games, **totals,
            'rule_used': uses, 'games_with_different_moves': changed,
            'better_results': better, 'worse_results': worse,
            'same_results': games - better - worse, 'paired_score_gain': mean_with_interval(deltas)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rule', choices=OPTIONAL_RULES, default='deny_rank')
    parser.add_argument('--pairs', type=int, default=100)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--opponent', choices=sorted(ENGINES), default='dummy')
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error('--pairs must be positive')
    print(json.dumps(compare(args.rule, args.pairs, args.seed, args.opponent), indent=2))


if __name__ == '__main__':
    main()
