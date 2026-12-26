from django.urls import path

from . import views

urlpatterns = [
    path("health", views.Health.as_view()),
    path("teams", views.Teams.as_view()),
    path("teams/check", views.TeamCheck.as_view()),
    path("dex", views.Dex.as_view()),
    path("dex/<str:species>", views.DexSpecies.as_view()),
    path("battles", views.Battles.as_view()),
    path("battles/<str:match_id>", views.BattleDetail.as_view()),
    path("battles/<str:match_id>/action", views.BattleAction.as_view()),
    path("battles/<str:match_id>/forfeit", views.BattleForfeit.as_view()),
]
