.PHONY: up down test logs verify

up:      ## застосунок, база і симулятор
	docker compose up --build

down:
	docker compose down

test:    ## усі тести в контейнері (unit + API на окремій тестовій базі)
	docker compose run --rm --build app pytest -q

logs:
	docker compose logs -f app

verify:  ## перевірка з нуля: тести, e2e з симулятором, down/up (PLATFORM=linux/amd64 для amd64)
	scripts/verify.sh
