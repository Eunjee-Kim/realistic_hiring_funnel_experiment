import json
import random
from otree.api import (
    BaseConstants, BaseSubsession, BaseGroup, BasePlayer,
    models, widgets, Page,
)
from .creator_pool import CREATORS, CREATOR_BY_ID


class C(BaseConstants):
    NAME_IN_URL       = 'influencer_funnel'
    PLAYERS_PER_GROUP = None
    NUM_ROUNDS        = 13
    GATE1_SHOW = 10
    GATE1_PICK = 5
    GATE2_PICK = 3
    CONDITION_STANDARD = 'standard'
    CONDITION_BLIND    = 'blind'
    SURVEY_ROUND       = 13


class Subsession(BaseSubsession):
    def creating_session(self):
        if self.round_number == 1:
            for player in self.get_players():
                _assign_condition(player)
                _build_all_stimuli(player)
        if self.round_number <= 12:
            for player in self.get_players():
                _load_round_stimulus(player, self.round_number)


def _assign_condition(player):
    cfg = player.session.config.get('condition', None)
    if cfg in (C.CONDITION_STANDARD, C.CONDITION_BLIND):
        player.participant.vars['condition'] = cfg
    else:
        player.participant.vars['condition'] = (
            C.CONDITION_STANDARD
            if player.id_in_subsession % 2 == 0
            else C.CONDITION_BLIND
        )
    player.condition = player.participant.vars['condition']

def _get_condition(player):
    condition = player.participant.vars.get('condition')
    if condition not in (C.CONDITION_STANDARD, C.CONDITION_BLIND):
        condition = player.field_maybe_none('condition')
    if condition not in (C.CONDITION_STANDARD, C.CONDITION_BLIND):
        cfg = player.session.config.get('condition', None)
        if cfg in (C.CONDITION_STANDARD, C.CONDITION_BLIND):
            condition = cfg
        else:
            condition = (
                C.CONDITION_STANDARD
                if player.id_in_subsession % 2 == 0
                else C.CONDITION_BLIND
            )
    player.participant.vars['condition'] = condition
    player.condition = condition
    return condition


def _build_all_stimuli(player):
    all_ids = [c['id'] for c in CREATORS]
    usage   = {cid: 0 for cid in all_ids}
    rounds  = {}
    for rnd in range(1, 13):
        eligible  = [cid for cid in all_ids if usage[cid] < 3]
        pool      = random.sample(eligible, min(C.GATE1_SHOW, len(eligible)))
        for cid in pool:
            usage[cid] += 1
        finalists = (
            random.sample(pool, min(3, len(pool)))
            if player.participant.vars['condition'] == C.CONDITION_BLIND
            else []
        )
        rounds[str(rnd)] = {'pool': pool, 'finalists': finalists}
    player.participant.vars['round_stimuli'] = rounds


def _load_round_stimulus(player, rnd):
    stimuli  = player.participant.vars.get('round_stimuli', {})
    rnd_data = stimuli.get(str(rnd), {'pool': [], 'finalists': []})
    player.round_pool_json      = json.dumps(rnd_data['pool'])
    player.round_finalists_json = json.dumps(rnd_data['finalists'])
    _get_condition(player)


def _ensure_round_stimulus(player, rnd):
    if not player.participant.vars.get('round_stimuli'):
        _build_all_stimuli(player)
    if player.field_maybe_none('round_pool_json') is None:
        _load_round_stimulus(player, rnd)
    if player.field_maybe_none('round_finalists_json') is None:
        stimuli = player.participant.vars.get('round_stimuli', {})
        rnd_data = stimuli.get(str(rnd), {'pool': [], 'finalists': []})
        player.round_finalists_json = json.dumps(rnd_data['finalists'])


class Group(BaseGroup):
    pass


class Player(BasePlayer):
    condition            = models.StringField()
    round_pool_json      = models.LongStringField(blank=True)
    round_finalists_json = models.LongStringField(blank=True)
    gate1_ratings_json    = models.LongStringField(blank=True)
    gate1_selections_json = models.LongStringField(blank=True)
    gate2_ratings_json    = models.LongStringField(blank=True)
    gate2_selections_json = models.LongStringField(blank=True)
    gate3_ratings_json = models.LongStringField(blank=True)
    hire_decision      = models.StringField(blank=True)
    # Intermediate storage — ratings submitted before selection pages
    gate1_ratings_submitted = models.LongStringField(blank=True)
    gate2_ratings_submitted = models.LongStringField(blank=True)
    gate3_ratings_submitted = models.LongStringField(blank=True)
    hired_true_quality = models.FloatField(blank=True)
    weight_gate1 = models.IntegerField(
        label='Stage 1 — Audience reach & fit', min=0, max=100, blank=True)
    weight_gate2 = models.IntegerField(
        label='Stage 2 — Content quality', min=0, max=100, blank=True)
    weight_gate3 = models.IntegerField(
        label='Stage 3 — Brand alignment', min=0, max=100, blank=True)
    open_ended_strategy = models.LongStringField(blank=True,
        label='Briefly describe how you made your partnership decisions.')
    age_range = models.StringField(blank=True,
        choices=['18-24','25-34','35-44','45-54','55-64','65+'],
        label='What is your age range?')
    gender = models.StringField(blank=True,
        choices=['Woman','Man','Non-binary / third gender',
                 'Prefer to self-describe','Prefer not to say'],
        label='What is your gender?')
    has_marketing_experience = models.BooleanField(blank=True,
        widget=widgets.RadioSelect,
        label='Do you have any experience in marketing or brand management?')
    survey_comments = models.LongStringField(blank=True,
        label='Any other comments about the study?')

    def compute_hire_quality(self):
        creator = CREATOR_BY_ID.get(self.hire_decision)
        if creator:
            self.hired_true_quality = round(
                (creator['score_gate1_quant'] +
                 creator['score_gate2_quant'] +
                 creator['score_gate3_quant']) / 3, 2
            )


def _get_creators(id_list):
    return [CREATOR_BY_ID[cid] for cid in id_list if cid in CREATOR_BY_ID]


def _rating_value(ratings, creator_id, gate_key, default=50):
    value = ratings.get(creator_id, default)
    if isinstance(value, dict):
        return value.get(gate_key, default)
    return value if isinstance(value, (int, float)) else default


def _cumulative_quality(player):
    qs = [
        p.hired_true_quality for p in player.in_all_rounds()
        if p.round_number <= 12 and p.hired_true_quality is not None
    ]
    return round(sum(qs) / len(qs), 1) if qs else None


class Introduction(Page):
    @staticmethod
    def is_displayed(player):
        return player.round_number == 1
    @staticmethod
    def vars_for_template(player):
        return dict(condition=player.participant.vars.get('condition'))


class Gate1(Page):
    form_model  = 'player'
    form_fields = ['gate1_ratings_json']
    @staticmethod
    def is_displayed(player):
        return (player.round_number <= 12 and
            _get_condition(player) == C.CONDITION_STANDARD)
    @staticmethod
    def vars_for_template(player):
        _ensure_round_stimulus(player, player.round_number)
        pool_ids = json.loads(player.field_maybe_none('round_pool_json') or '[]')
        creators = _get_creators(pool_ids)
        return dict(
            round_number=player.round_number,
            creators=creators,
            creators_json=json.dumps(creators),
            n_advance=C.GATE1_PICK,
        )

    @staticmethod
    def before_next_page(player, timeout_happened):
        # ratings are already saved via form_fields — ensure participant vars reflect them
        player.participant.vars['gate1_ratings'] = json.loads(player.gate1_ratings_json or '{}')


class Gate2(Page):
    form_model  = 'player'
    form_fields = ['gate2_ratings_json']
    @staticmethod
    def is_displayed(player):
        return (player.round_number <= 12 and
            _get_condition(player) == C.CONDITION_STANDARD)
    @staticmethod
    def vars_for_template(player):
        g1_ids     = player.participant.vars.get('gate1_selections', [])
        g1_ratings = json.loads(player.gate1_ratings_json or '{}')
        creators   = _get_creators(g1_ids)
        for c in creators:
            c['rating_gate1'] = g1_ratings.get(c['id'])
        return dict(
            round_number=player.round_number,
            creators=creators,
            creators_json=json.dumps(creators),
            n_advance=C.GATE2_PICK,
        )

    @staticmethod
    def before_next_page(player, timeout_happened):
        player.participant.vars['gate2_ratings'] = json.loads(player.gate2_ratings_json or '{}')


class Gate3(Page):
    form_model  = 'player'
    form_fields = ['gate3_ratings_json']
    @staticmethod
    def is_displayed(player):
        return (player.round_number <= 12 and
            _get_condition(player) == C.CONDITION_STANDARD)
    @staticmethod
    def vars_for_template(player):
        finalist_ids = player.participant.vars.get('gate2_selections', [])
        creators = _get_creators(finalist_ids)
        g1_ratings   = json.loads(player.gate1_ratings_json or '{}')
        g2_ratings   = json.loads(player.gate2_ratings_json or '{}')
        for c in creators:
            c['rating_gate1'] = _rating_value(g1_ratings, c['id'], 'g1', default=None)
            c['rating_gate2'] = _rating_value(g2_ratings, c['id'], 'g2', default=None)
        return dict(
            round_number=player.round_number,
            creators=creators,
            creators_json=json.dumps(creators),
            condition=player.condition,
            is_blind=False,
        )

    @staticmethod
    def before_next_page(player, timeout_happened):
        player.participant.vars['gate3_ratings'] = json.loads(player.gate3_ratings_json or '{}')


class RoundResult(Page):
    @staticmethod
    def is_displayed(player):
        return player.round_number <= 12
    @staticmethod
    def vars_for_template(player):
        hired = CREATOR_BY_ID.get(player.hire_decision, {})
        return dict(
            round_number=player.round_number,
            hired_handle=hired.get('handle', '—'),
            hired_title=hired.get('title', '—'),
            hired_quality=player.hired_true_quality,
            cumulative_quality=_cumulative_quality(player),
        )


class Survey(Page):
    form_model  = 'player'
    form_fields = [
        'weight_gate1', 'weight_gate2', 'weight_gate3',
        'open_ended_strategy', 'age_range', 'gender',
        'has_marketing_experience', 'survey_comments',
    ]
    @staticmethod
    def is_displayed(player):
        return player.round_number == C.SURVEY_ROUND
    @staticmethod
    def error_message(player, values):
        total = (
            (values.get('weight_gate1') or 0) +
            (values.get('weight_gate2') or 0) +
            (values.get('weight_gate3') or 0)
        )
        if total != 100:
            return f'Weights must sum to 100. Current total: {total}.'


class FinalPage(Page):
    @staticmethod
    def is_displayed(player):
        return player.round_number == C.SURVEY_ROUND
    @staticmethod
    def vars_for_template(player):
        return dict(
            avg_quality=_cumulative_quality(player),
            completion_code=player.session.config.get(
                'prolific_completion_code', 'XXXXXXXX'),
        )


class Gate1Select(Page):
    """Standard only — show participant's own Gate 1 ratings, select 5 to advance."""
    form_model  = 'player'
    form_fields = ['gate1_selections_json']

    @staticmethod
    def is_displayed(player):
        return (player.round_number <= 12 and
                player.condition == C.CONDITION_STANDARD)

    @staticmethod
    def vars_for_template(player):
        pool_ids = json.loads(player.round_pool_json or '[]')
        creators = _get_creators(pool_ids)
        ratings = player.participant.vars.get('gate1_ratings', json.loads(player.gate1_ratings_json or '{}'))
        for c in creators:
            c['my_rating'] = ratings.get(c['id'], 50)
        creators_sorted = sorted(creators, key=lambda c: c['my_rating'], reverse=True)
        return dict(
            round_number   = player.round_number,
            creators       = creators_sorted,
            creators_json  = json.dumps(creators_sorted),
            n_advance      = C.GATE1_PICK,
        )

    @staticmethod
    def before_next_page(player, timeout_happened):
        selections = json.loads(player.gate1_selections_json or '[]')
        player.participant.vars['gate1_selections'] = selections


class Gate2Select(Page):
    """Standard only — show participant's own Gate 2 ratings alongside Gate 1, select 3."""
    form_model  = 'player'
    form_fields = ['gate2_selections_json']

    @staticmethod
    def is_displayed(player):
        return (player.round_number <= 12 and
                player.condition == C.CONDITION_STANDARD)

    @staticmethod
    def vars_for_template(player):
        g1_ids   = player.participant.vars.get('gate1_selections', [])
        creators = _get_creators(g1_ids)
        g1_ratings = player.participant.vars.get('gate1_ratings', json.loads(player.gate1_ratings_json or '{}'))
        g2_ratings = player.participant.vars.get('gate2_ratings', json.loads(player.gate2_ratings_json or '{}'))
        for c in creators:
            c['rating_gate1'] = g1_ratings.get(c['id'], 50)
            c['rating_gate2'] = g2_ratings.get(c['id'], 50)
        creators_sorted = sorted(creators, key=lambda c: c['rating_gate2'], reverse=True)
        return dict(
            round_number   = player.round_number,
            creators       = creators_sorted,
            creators_json  = json.dumps(creators_sorted),
            n_advance      = C.GATE2_PICK,
        )

    @staticmethod
    def before_next_page(player, timeout_happened):
        selections = json.loads(player.gate2_selections_json or '[]')
        player.participant.vars['gate2_selections'] = selections
        stimuli = player.participant.vars.get('round_stimuli', {})
        key = str(player.round_number)
        if key in stimuli:
            stimuli[key]['finalists'] = selections
            player.participant.vars['round_stimuli'] = stimuli


class Gate3Select(Page):
    """Standard only — show all three ratings for finalists, make hire decision."""
    form_model  = 'player'
    form_fields = ['hire_decision']

    @staticmethod
    def is_displayed(player):
        return (player.round_number <= 12 and
                player.condition == C.CONDITION_STANDARD)

    @staticmethod
    def vars_for_template(player):
        finalist_ids = player.participant.vars.get('gate2_selections', [])
        creators     = _get_creators(finalist_ids)
        g1_ratings   = player.participant.vars.get('gate1_ratings', json.loads(player.gate1_ratings_json or '{}'))
        g2_ratings   = player.participant.vars.get('gate2_ratings', json.loads(player.gate2_ratings_json or '{}'))
        g3_ratings   = player.participant.vars.get('gate3_ratings', json.loads(player.gate3_ratings_json or '{}'))
        for c in creators:
            c['rating_gate1'] = _rating_value(g1_ratings, c['id'], 'g1')
            c['rating_gate2'] = _rating_value(g2_ratings, c['id'], 'g2')
            c['rating_gate3'] = _rating_value(g3_ratings, c['id'], 'g3')
        return dict(
            round_number  = player.round_number,
            creators      = creators,
            creators_json = json.dumps(creators),
            is_blind      = False,
        )

    @staticmethod
    def before_next_page(player, timeout_happened):
        player.compute_hire_quality()


class Gate3Blind(Page):
    """Blind condition only — rate all three gates simultaneously and hire."""
    form_model  = 'player'
    form_fields = ['gate3_ratings_json', 'hire_decision']

    @staticmethod
    def is_displayed(player):
        return (player.round_number <= 12 and
                player.condition == C.CONDITION_BLIND)

    @staticmethod
    def vars_for_template(player):
        _ensure_round_stimulus(player, player.round_number)
        finalist_ids = json.loads(player.field_maybe_none('round_finalists_json') or '[]')
        creators     = _get_creators(finalist_ids)
        g1_ratings   = player.participant.vars.get('gate1_ratings', json.loads(player.gate1_ratings_json or '{}'))
        g2_ratings   = player.participant.vars.get('gate2_ratings', json.loads(player.gate2_ratings_json or '{}'))
        g3_ratings   = player.participant.vars.get('gate3_ratings', json.loads(player.gate3_ratings_json or '{}'))
        for c in creators:
            c['rating_gate1'] = _rating_value(g1_ratings, c['id'], 'g1')
            c['rating_gate2'] = _rating_value(g2_ratings, c['id'], 'g2')
            c['rating_gate3'] = _rating_value(g3_ratings, c['id'], 'g3')
        return dict(
            round_number  = player.round_number,
            condition     = player.condition,
            creators      = creators,
            creators_json = json.dumps(creators),
            is_blind      = True,
        )

    @staticmethod
    def before_next_page(player, timeout_happened):
        player.compute_hire_quality()


page_sequence = [
    Introduction,
    Gate1,        # Standard: rate 10 creators
    Gate1Select,  # Standard: see own ratings, select 5
    Gate2,        # Standard: rate 5 survivors
    Gate2Select,  # Standard: see own ratings, select 3
    Gate3,        # Standard: rate 3 finalists on brand fit
    Gate3Select,  # Standard: see all three ratings, hire one
    Gate3Blind,   # Blind: rate all three gates + hire on one page
    RoundResult,
    Survey,
    FinalPage,
]
