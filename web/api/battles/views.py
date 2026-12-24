"""REST endpoints for playing the bot. The page polls GET /api/battles/<id> for state.

    GET  /api/health
    GET  /api/teams?offset=0&limit=50
    POST /api/battles                    {"team_id": 3} or {"team": "<export text>"}
    GET  /api/battles/<id>?since=N       state, plus the battle log from line N
    POST /api/battles/<id>/action        {"decision": 4, "move": "earthquake", "tera": false}
                                         {"decision": 4, "switch": "p1: Great Tusk"}
                                         {"decision": 1, "lead": "p1: Great Tusk"}   (team preview)
    POST /api/battles/<id>/forfeit
"""

from __future__ import annotations

from functools import wraps

from django.conf import settings
from rest_framework import status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .arena import Busy, ChoiceError, NotFound, StaleChoice
from .serializers import Action, NewBattle
from .services import get_arena
from .teams import TeamError, catalog, validate


def errors_as_responses(view):
    """Turn the arena's and the team checker's exceptions into HTTP errors."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except NotFound:
            return Response({"detail": "no such battle (it may have ended and been cleaned up)"},
                            status=status.HTTP_404_NOT_FOUND)
        except StaleChoice as e:
            return Response({"detail": str(e)}, status=status.HTTP_409_CONFLICT)
        except ChoiceError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except TeamError as e:
            return Response({"detail": "team rejected", "errors": e.errors}, status=status.HTTP_400_BAD_REQUEST)
        except Busy as e:
            return Response({"detail": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return wrapper


def int_param(request, name: str, default: int, lo: int, hi: int) -> int:
    try:
        return min(hi, max(lo, int(request.query_params.get(name, default))))
    except ValueError:
        return default


class Health(APIView):
    def get(self, request):
        arena = get_arena()
        return Response({"ok": True, "checkpoint": settings.POKEML_CHECKPOINT.name, "battles": arena.count()})


class Teams(APIView):
    @errors_as_responses
    def get(self, request):
        teams = catalog()
        offset = int_param(request, "offset", 0, 0, len(teams))
        limit = int_param(request, "limit", 50, 1, 200)
        page = [{k: t[k] for k in ("id", "name", "species")} for t in teams[offset:offset + limit]]
        return Response({"count": len(teams), "offset": offset, "results": page})


class Battles(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "new_battle"

    @errors_as_responses
    def post(self, request):
        body = NewBattle(data=request.data)
        body.is_valid(raise_exception=True)
        if "team_id" in body.validated_data:
            teams = catalog()
            i = body.validated_data["team_id"]
            if i >= len(teams):
                raise TeamError([f"team_id must be below {len(teams)}"])
            packed = teams[i]["packed"]
        else:
            packed = validate(body.validated_data["team"])
        arena = get_arena()
        match_id = arena.start(packed)
        return Response(arena.state(match_id), status=status.HTTP_201_CREATED)


class BattleDetail(APIView):
    @errors_as_responses
    def get(self, request, match_id: str):
        return Response(get_arena().state(match_id, since=int_param(request, "since", 0, 0, 10**7)))


class BattleAction(APIView):
    @errors_as_responses
    def post(self, request, match_id: str):
        body = Action(data=request.data)
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        arena = get_arena()
        arena.act(match_id, data.pop("decision"), data)
        return Response(arena.state(match_id))


class BattleForfeit(APIView):
    @errors_as_responses
    def post(self, request, match_id: str):
        arena = get_arena()
        arena.forfeit(match_id)
        return Response(arena.state(match_id))
