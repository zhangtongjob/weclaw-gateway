#!/bin/sh
set -e

mkdir -p /app/data /app/data/media_tmp

if [ ! -f "/app/data/config.yaml" ]; then
    echo "Initializing default /app/data/config.yaml from template..."
    cp /app/config.example.yaml /app/data/config.yaml
fi

echo "Running database migrations..."
alembic upgrade head

exec "$@"
