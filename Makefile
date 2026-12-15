.PHONY: up down test logs

up:      ## застосунок, база і симулятор
	docker compose up --build

down:
	docker compose down

test:    ## усі тести в контейнері (unit + API на окремій тестовій базі)
	docker compose run --rm --build app pytest -q

logs:
	docker compose logs -f app
