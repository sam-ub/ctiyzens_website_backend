"""
Shared pytest fixtures: async test client (httpx.AsyncClient + ASGITransport
against the `main.app` instance) and a DB session fixture.

TODO: decide test DB strategy (dedicated Postgres schema/db vs transactional
rollback per test) once the real models exist.
"""

# TODO: implement fixtures
