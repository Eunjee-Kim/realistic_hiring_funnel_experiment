from os import environ

SESSION_CONFIGS = [
    dict(
        name='influencer_funnel_standard',
        display_name='Influencer Funnel — Standard condition',
        app_sequence=['influencer_funnel'],
        num_demo_participants=2,
        condition='standard',
        prolific_completion_code='XXXXXXXX',
    ),
    dict(
        name='influencer_funnel_blind',
        display_name='Influencer Funnel — Blind condition',
        app_sequence=['influencer_funnel'],
        num_demo_participants=2,
        condition='blind',
        prolific_completion_code='XXXXXXXX',
    ),
    dict(
        name='influencer_funnel_mixed',
        display_name='Influencer Funnel — Mixed (alternating assignment)',
        app_sequence=['influencer_funnel'],
        num_demo_participants=4,
        prolific_completion_code='XXXXXXXX',
    ),
]

SESSION_CONFIG_DEFAULTS = dict(
    real_world_currency_per_point=0.10,
    participation_fee=5.00,
    doc='',
)

PARTICIPANT_FIELDS = [
    'condition',
    'round_stimuli',
    'gate1_selections',
    'gate2_selections',
]

SESSION_FIELDS = []
LANGUAGE_CODE = 'en'
REAL_WORLD_CURRENCY_CODE = 'USD'
USE_POINTS = True
ROOMS = []
ADMIN_USERNAME = 'admin'
ADMIN_PASSWORD = environ.get('OTREE_ADMIN_PASSWORD', 'admin')
DEMO_PAGE_INTRO_HTML = ''
SECRET_KEY = environ.get('OTREE_SECRET_KEY', 'changeme_for_production')
INSTALLED_APPS = ['otree']
