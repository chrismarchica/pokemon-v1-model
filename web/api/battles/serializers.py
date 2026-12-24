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
