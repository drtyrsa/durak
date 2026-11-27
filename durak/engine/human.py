"""A Durak player whose decisions can be followed at the table."""
import argparse
from dataclasses import dataclass
from textwrap import fill

from durak.engine.base import BaseEngine
from durak.utils.cards import CardSet, DurakCard


@dataclass
class Turn:
    table: tuple
    options: list  # At most two single cards, or a legal batch when the opponent takes.
    stock: int
    enemy_count: int


class HumanEngine(BaseEngine):
    def __init__(self, *, without=None):
        if without is not None and without not in OPTIONAL_RULES:
            raise ValueError('Unknown optional rule: ' + str(without))
        self.without = without
        self.explain_decisions = False

    def init(self, trump):
        self._bottom = DurakCard(trump)
        self._trump = self._bottom.suit
        self._stock_had_cards = False
        self._discard_count = 0
        self._trump_ace_discarded = False
        self._cards = CardSet([], trump)
        self.remembered = ()
        self.trumped_suit = None
        self._pending_attack = None
        self.last_decision = None
        return 'ok'

    def _remember(self, cards):
        def priority(card):
            return (card.suit != self._trump, -card.numeric_rank, card.suit)

        self.remembered = tuple(sorted(set(self.remembered).union(cards), key=priority)[:2])

    def _low_plain(self, card):
        return card.suit != self._trump and card.numeric_rank <= 4

    def deal(self, cards, gamedata):
        self._cards.update(cards)
        # The controller appends the freshly beaten table at each refill.
        discarded = gamedata.get('discarded')
        if discarded is not None and not self._trump_ace_discarded:
            trump_ace = 'A' + self._trump
            self._trump_ace_discarded = any(
                str(card) == trump_ace for card in discarded[self._discard_count:])
            self._discard_count = len(discarded)
        # The protocol can go straight to a refill, hiding the last response.
        # In that case we can no longer vouch for either possible covering card.
        spent = self._cards.intersection(self.remembered)
        attack = self._pending_attack
        if attack is not None:
            spent.update(c for c in self.remembered
                         if (c.suit == attack.suit and c > attack)
                         or (c.suit == self._trump and attack.suit != self._trump))
        self.remembered = tuple(c for c in self.remembered if c not in spent)
        self._pending_attack = None
        if self._stock_had_cards and gamedata['deck_count'] == 0:
            if self._bottom not in self._cards:
                self._remember([self._bottom])
        self._stock_had_cards = gamedata['deck_count'] > 0
        return 'ok'

    def _observe(self, table):
        self._pending_attack = None
        self.remembered = tuple(c for c in self.remembered if c not in table)

    def move(self, on_table, gamedata):
        table = tuple(map(DurakCard, on_table))
        self._observe(table)
        if table:
            attack, cover = table[-2:]
            if self._low_plain(attack):
                if cover.suit == self._trump:
                    self.trumped_suit = attack.suit
                elif attack.suit == self.trumped_suit:
                    self.trumped_suit = None
        options = self._cards.cards_that_can_be_added_to(table)[:2]
        chosen = self._choose('continue' if table else 'lead', table, options, gamedata)
        if chosen:
            self._pending_attack = chosen[0]
        return ' '.join(map(str, chosen))

    def respond(self, on_table, gamedata):
        table = tuple(map(DurakCard, on_table))
        self._observe(table)
        options = self._cards.cards_that_can_beat(table[-1])[:2]
        chosen = self._choose('defend', table, options, gamedata)
        return ' '.join(map(str, chosen))

    def give_more(self, on_table, gamedata):
        table = tuple(map(DurakCard, on_table))
        self._observe(table)
        limit = max(0, gamedata['enemy_count'] - 1)
        options = self._cards.cards_that_can_be_added_to(table)[:limit]
        chosen = self._choose('pickup', table, options, gamedata)
        self._remember(table + chosen)
        return ' '.join(map(str, chosen))

    def _choose(self, phase, table, options, data):
        turn = Turn(table, options, data['deck_count'], data['enemy_count'])
        for rule in self.rules(phase):
            chosen = rule(turn)
            if chosen is None:
                continue
            if self.explain_decisions:
                self.last_decision = {
                    'strategy': 'human', 'rule': rule.__name__, 'reason': rule.__doc__,
                    'chosen': list(map(str, chosen)), 'remembered': list(map(str, self.remembered)),
                    'trumped_suit': self.trumped_suit,
                    'trump_ace_discarded': self._trump_ace_discarded,
                }
            self._cards.difference_update(chosen)
            return chosen
        raise AssertionError('Incomplete playbook for ' + phase)

    def rules(self, phase):
        return (getattr(self, name) for name in PLAYBOOK[phase] if name != self.without)

    def ace_finish(self, turn):
        """With the stock empty and two cards in hand, lead the trump ace if you have it."""
        if not turn.stock and len(self._cards) == 2:
            for card in turn.options:
                if card.suit == self._trump and card.rank == 'A':
                    return (card,)

    def plain_ace_finish(self, turn):
        """With the stock empty and two cards each, lead the ace from two cards of the same plain suit if the trump ace has been discarded."""
        if (turn.stock or turn.enemy_count != 2 or len(self._cards) != 2
                or not self._trump_ace_discarded):
            return
        low, high = turn.options
        if low.suit == high.suit and high.suit != self._trump and high.rank == 'A':
            return (high,)

    def probe_suit(self, turn):
        """Of your two cheapest cards, lead a low plain card in the suit where you last saw them trump a low card."""
        for card in turn.options:
            if self._low_plain(card) and card.suit == self.trumped_suit:
                return (card,)

    def lead_pair(self, turn):
        """Of your two cheapest cards, lead a low plain card if you hold another plain card of its rank. That gives you a follow-up."""
        for card in turn.options:
            if self._low_plain(card) and any(other.rank == card.rank and other.suit != card.suit
                                              and other.suit != self._trump for other in self._cards):
                return (card,)

    def cheapest(self, turn):
        """Play your cheapest legal card."""
        return (turn.options[0],)

    def bottom_draw(self, turn):
        """With two cards in the stock and five in each hand, add your cheapest matching plain card. The extra attack gives you the face-up trump at the refill."""
        if turn.stock == 2 and len(self._cards) == turn.enemy_count == 5:
            if turn.options and turn.options[0].suit != self._trump:
                return (turn.options[0],)

    def keep_attacking(self, turn):
        """Add your cheapest matching card if it is low and plain. Once the stock is empty, add any cheapest match."""
        if turn.options and (not turn.stock or self._low_plain(turn.options[0])):
            return (turn.options[0],)

    def stop(self, turn):
        """End the attack."""
        return ()

    def take_for_trump(self, turn):
        """On the opening attack, take a plain jack or higher if beating it costs your only trump, that trump is a jack or higher, at least six stock cards remain, and you hold at most six cards."""
        if (len(turn.table) == 1 and turn.stock >= 6 and len(self._cards) <= 6
                and turn.table[-1].suit != self._trump and turn.table[-1].numeric_rank >= 5
                and turn.options and turn.options[0].suit == self._trump
                and turn.options[0].numeric_rank >= 5 and len(self._cards.trumps()) == 1):
            return ()

    def deny_rank(self, turn):
        """If they have cards left and your cheapest plain cover opens a rank you remember they hold, use the next plain cover if it is at most two ranks higher and opens no remembered rank."""
        if len(turn.options) < 2 or not turn.enemy_count:
            return
        cheap, alternative = turn.options
        if alternative.suit == self._trump or alternative.numeric_rank - cheap.numeric_rank > 2:
            return
        fresh = {c.rank for c in self.remembered} - {c.rank for c in turn.table}
        if cheap.rank in fresh and alternative.rank not in fresh:
            return (alternative,)

    def cover_or_take(self, turn):
        """Beat the attack with your cheapest legal card. If you have no cover, take."""
        return tuple(turn.options[:1])

    def empty_hand(self, turn):
        """With the stock empty, throw in your entire hand if every card fits."""
        if not turn.stock and len(turn.options) == len(self._cards):
            return tuple(turn.options)

    def throw_low(self, turn):
        """Throw in as many matching low plain cards as will fit, cheapest first. Keep the rest."""
        return tuple(c for c in turn.options if self._low_plain(c))


PLAYBOOK = {
    'lead': ('ace_finish', 'plain_ace_finish', 'probe_suit', 'lead_pair', 'cheapest'),
    'continue': ('bottom_draw', 'keep_attacking', 'stop'),
    'defend': ('take_for_trump', 'deny_rank', 'cover_or_take'),
    'pickup': ('empty_hand', 'throw_low'),
}
OPTIONAL_RULES = tuple(name for rules in PLAYBOOK.values() for name in rules[:-1])

HEADINGS = {'lead': 'Leading', 'continue': 'After they beat your attack',
            'defend': 'Defending', 'pickup': 'When they take'}


def manual(engine=None):
    engine = engine or HumanEngine()
    paragraphs = [
        'How to play like Human',
        'Read the rules for this turn from the top. Use the first one that applies. '
        'The stock is the pile you draw from. A plain card is any non-trump. Low means '
        'six through ten. A rank opens when it first appears on the table this round. '
        'The attacker can then add another card of that rank.',
        'For a single play, compare only your two cheapest legal cards. Look at plain '
        'cards before trumps, lowest rank first. Break ties in clubs, diamonds, hearts, '
        'spades order. When they take, you can add at most one fewer card than they '
        'still hold.',
        'What to remember',
        'When you see a pickup, remember up to two of their cards from the table, '
        'your throw-ins and your previous two. Keep trumps first, then higher ranks. '
        'Use the same suit order for ties. When the stock runs out, include the face-up '
        'trump if they drew it. Cross off cards as they appear on the table or in your hand. '
        'If you miss their final reply before a refill, forget any remembered card that '
        'could have beaten your last attack.',
        'Remember one suit where you saw them trump a six through ten. Replace it when '
        'you see that happen in another suit. Erase it when you see them beat a low card '
        'of that suit naturally. Keep your suit note when they take.',
        'Watch for the trump ace. Count it as gone only when it goes into the discard '
        'pile after a successful defence.',
    ]
    for phase, heading in HEADINGS.items():
        paragraphs.extend([heading, '\n'.join(
            fill(rule.__doc__, width=78, initial_indent=f'{i}. ', subsequent_indent='   ')
            for i, rule in enumerate(engine.rules(phase), 1))])
    paragraphs.append('At the table')
    if engine.without != 'deny_rank':
        paragraphs.append('They attack with 7♣. You have 8♣ and 9♣, and you remember '
                          'them picking up 8♦. Play 9♣. Playing 8♣ would let them throw '
                          'in 8♦. If an eight is already on the table, use 8♣ and save the nine.')
    if engine.without != 'plain_ace_finish':
        paragraphs.append('The stock is empty and you each have two cards. Hearts are trump '
                          'and A♥ just went into the discard pile. From Q♠ and A♠, lead A♠. '
                          'If they cover with Q♥, throw in Q♠. If they take, lead Q♠ next.')
    return '\n\n'.join(fill(p, width=78) if '\n' not in p else p for p in paragraphs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manual', action='store_true', help='print the playing guide')
    args = parser.parse_args(argv)
    if args.manual:
        print(manual())
    else:
        HumanEngine().run()


if __name__ == '__main__':
    main()
