from rest_framework import serializers


class NewBattle(serializers.Serializer):
    """Pick a ready-made team by id, or paste one in Showdown's export format."""
    team_id = serializers.IntegerField(required=False, min_value=0)
    team = serializers.CharField(required=False, trim_whitespace=True, max_length=10_000)

    def validate(self, data):
        if ("team_id" in data) == ("team" in data):
            raise serializers.ValidationError("send exactly one of team_id or team")
        return data


class Action(serializers.Serializer):
    """Answer the decision the state endpoint is showing: a lead, a move (maybe with Tera) or a switch."""
    decision = serializers.IntegerField(min_value=1)
    lead = serializers.CharField(required=False)
    move = serializers.CharField(required=False)
    tera = serializers.BooleanField(required=False, default=False)
    switch = serializers.CharField(required=False)

    def validate(self, data):
        if sum(k in data for k in ("lead", "move", "switch")) != 1:
            raise serializers.ValidationError("send exactly one of lead, move or switch")
        if data.get("tera") and "move" not in data:
            raise serializers.ValidationError("tera goes with a move")
        return data


# --- responses: these only document the JSON (for the OpenAPI schema and the page's types) ---

class Move(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()
    type = serializers.CharField(allow_null=True)
    category = serializers.CharField(allow_null=True)
    base_power = serializers.IntegerField()
    accuracy = serializers.FloatField()
    pp = serializers.IntegerField()
    max_pp = serializers.IntegerField()


class SeenMove(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()
    type = serializers.CharField(allow_null=True)
    category = serializers.CharField(allow_null=True)


class OwnMon(serializers.Serializer):
    """One of the visitor's own Pokémon: everything is known."""
    id = serializers.CharField(help_text='Showdown identifier, e.g. "p1: Great Tusk"; used for switches and leads')
    species = serializers.CharField(help_text="species id, e.g. greattusk")
    name = serializers.CharField(help_text="display name, e.g. Great Tusk")
    sprite = serializers.CharField(help_text="Showdown sprite file name, e.g. weezing-galar")
    types = serializers.ListField(child=serializers.CharField(), help_text='base types, lowercase: ["ground", "fighting"]')
    level = serializers.IntegerField()
    hp = serializers.IntegerField(allow_null=True)
    max_hp = serializers.IntegerField(allow_null=True)
    hp_fraction = serializers.FloatField()
    status = serializers.CharField(allow_null=True)
    active = serializers.BooleanField()
    fainted = serializers.BooleanField()
    item = serializers.CharField(allow_null=True, help_text="display name, e.g. Heavy-Duty Boots")
    ability = serializers.CharField(allow_null=True, help_text="display name")
    tera_type = serializers.CharField(allow_null=True)
    terastallized = serializers.BooleanField()
    boosts = serializers.DictField(child=serializers.IntegerField())
    stats = serializers.DictField(child=serializers.IntegerField(allow_null=True))
    moves = Move(many=True)


class TheirMon(serializers.Serializer):
    """An opposing Pokémon: only what has been revealed."""
    species = serializers.CharField()
    name = serializers.CharField()
    sprite = serializers.CharField(help_text="Showdown sprite file name, e.g. weezing-galar")
    types = serializers.ListField(child=serializers.CharField(), help_text='base types, lowercase: ["ground", "fighting"]')
    level = serializers.IntegerField()
    hp_fraction = serializers.FloatField()
    status = serializers.CharField(allow_null=True)
    active = serializers.BooleanField()
    fainted = serializers.BooleanField()
    item = serializers.CharField(allow_null=True, help_text='display name; null = not revealed yet; "none" = it has no item')
    ability = serializers.CharField(allow_null=True)
    tera_type = serializers.CharField(allow_null=True, help_text="only once it has Terastallized")
    terastallized = serializers.BooleanField()
    boosts = serializers.DictField(child=serializers.IntegerField())
    moves = SeenMove(many=True, help_text="revealed moves")


class Field(serializers.Serializer):
    """Display names; the sides map a condition (e.g. "Spikes") to its layers or start turn."""
    weather = serializers.ListField(child=serializers.CharField())
    terrain = serializers.ListField(child=serializers.CharField())
    your_side = serializers.DictField(child=serializers.IntegerField())
    their_side = serializers.DictField(child=serializers.IntegerField())


class Options(serializers.Serializer):
    """What the visitor may send now: leads at team preview, otherwise moves and switches."""
    leads = serializers.ListField(child=serializers.CharField(), required=False)
    moves = Move(many=True, required=False)
    switches = serializers.ListField(child=serializers.CharField(), required=False)
    can_tera = serializers.BooleanField(required=False)
    force_switch = serializers.BooleanField(required=False)
    trapped = serializers.BooleanField(required=False)


class BattleState(serializers.Serializer):
    id = serializers.CharField()
    status = serializers.ChoiceField(["starting", "your_turn", "waiting", "finished", "error"])
    decision = serializers.IntegerField(allow_null=True, help_text="send this back with your action")
    kind = serializers.ChoiceField(["teampreview", "move"], allow_null=True)
    turn = serializers.IntegerField()
    result = serializers.ChoiceField(["won", "lost", "tie"], allow_null=True)
    error = serializers.CharField(allow_null=True)
    team = OwnMon(many=True)
    opponent = TheirMon(many=True)
    field = Field()
    options = Options(allow_null=True)
    log = serializers.ListField(child=serializers.CharField(), help_text="Showdown protocol lines from `since` on")
    log_next = serializers.IntegerField(help_text="pass as `since` next time")


class TeamSummary(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    species = serializers.ListField(child=serializers.CharField(), help_text="display names")
    sprites = serializers.ListField(child=serializers.CharField(), help_text="Showdown sprite file names")


class TeamPage(serializers.Serializer):
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    results = TeamSummary(many=True)


class Health(serializers.Serializer):
    ok = serializers.BooleanField()
    checkpoint = serializers.CharField()
    battles = serializers.IntegerField()


class Error(serializers.Serializer):
    detail = serializers.CharField()
    errors = serializers.ListField(child=serializers.CharField(), required=False)
