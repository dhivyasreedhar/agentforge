# Getting Started

Welcome to the sample widget service. This guide covers installation,
configuration, and troubleshooting.

## Installation

Install the package from the local registry:

```bash
pip install sample-widget-service
```

Then verify the install worked:

```bash
widget-service --version
```

## Configuration

The service reads a YAML config file at startup.

```yaml
server:
  host: 0.0.0.0
  port: 8080
database:
  url: postgresql://localhost/widgets
  pool_size: 10
```

Environment variables override any config file value with the same name,
uppercased and prefixed with `WIDGET_`.

### Advanced Options

Some options are only available via environment variables:

```yaml
cache:
  backend: redis
  ttl_seconds: 300
```

## Troubleshooting

### Service won't start

Check that the configured port is not already in use:

```bash
lsof -i :8080
```

If another process is using the port, either stop it or change
`server.port` in the config file.

### Database connection errors

Verify the database URL is reachable from the service host, and that
the configured pool size is not larger than the database's max
connection limit.
