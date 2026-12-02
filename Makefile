DAYS ?= 365

.PHONY: up down logs backfill probe sync score test bot-logs backup psql

up:            ## build and start everything
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100 garmin-sync

backfill:      ## make backfill DAYS=730
	docker compose run --rm garmin-sync python -m garmin_sync.main backfill --days $(DAYS)

probe:         ## print which fields Garmin returns; raw JSON lands in data/probe/
	docker compose run --rm --no-deps garmin-sync python -m garmin_sync.probe

sync:          ## one catch-up sync right now
	docker compose run --rm garmin-sync python -m garmin_sync.main sync

score:         ## recompute recovery/strain from stored data (after tuning scoring.py)
	docker compose run --rm garmin-sync python -m garmin_sync.main score

test:
	docker compose run --rm --no-deps garmin-sync python -m pytest -q -p no:cacheprovider tests
	docker compose run --rm --no-deps telegram-bot python -m pytest -q -p no:cacheprovider tests

bot-logs:
	docker compose logs -f --tail=100 telegram-bot

backup:        ## dump the whole database to data/backup-YYYY-MM-DD.sql.gz
	docker compose exec -T postgres sh -c 'pg_dump -U $$POSTGRES_USER $$POSTGRES_DB' | gzip > data/backup-$$(date +%F).sql.gz
	@ls -lh data/backup-$$(date +%F).sql.gz

psql:
	docker compose exec postgres sh -c 'psql -U $$POSTGRES_USER $$POSTGRES_DB'
