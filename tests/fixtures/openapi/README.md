# OpenAPI fixtures

`petstore_openapi_3.0.json` is a real, unmodified snapshot of the public Swagger
Petstore demo spec, fetched from `https://petstore3.swagger.io/api/v3/openapi.json`
during the tool execution framework's development (title "Swagger Petstore - OpenAPI 3.0", version 1.0.27).
Used by `tests/unit/tools/adapters/test_openapi.py` so the OpenAPI adapter is tested
against a genuine, non-fabricated spec without making a live network call in every
unit test run.
