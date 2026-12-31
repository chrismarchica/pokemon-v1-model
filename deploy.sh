#!/bin/bash
# Build and deploy the website to Cloud Run. See "Deploy to Cloud Run" in README.md.
#   PROJECT=my-gcp-project ./deploy.sh          (REGION and SERVICE are optional)
set -euo pipefail
cd "$(dirname "$0")"
: "${PROJECT:?set PROJECT to your Google Cloud project id}"
REGION=${REGION:-us-east1}
SERVICE=${SERVICE:-pokeml}

for f in checkpoints/rl/{model.pt,config.json,vocab.json} data/teams/test.jsonl; do
    [ -f "$f" ] || { echo "missing $f (see README.md)" >&2; exit 1; }
done

# One instance: battles live in memory. No CPU throttling: the bot and Showdown work between requests.
# The secret key is new each deploy; nothing signed with it outlives one (no logins or sessions).
gcloud run deploy "$SERVICE" --source . --project "$PROJECT" --region "$REGION" --allow-unauthenticated \
    --cpu 2 --memory 4Gi --no-cpu-throttling --cpu-boost \
    --min-instances 0 --max-instances 1 --concurrency 80 \
    --set-env-vars "DJANGO_ALLOWED_HOSTS=${ALLOWED_HOSTS:-.run.app},DJANGO_SECRET_KEY=$(openssl rand -hex 32)"
