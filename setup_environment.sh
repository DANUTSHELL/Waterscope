#!/bin/bash
set -e

if ! command -v docker &> /dev/null; then
    echo "Docker is not installed. Please install Docker first."
    exit 1
fi

if [ ! -f .env ]; then
    cp .env.example .env
    echo "Please edit .env file with your actual credentials"
    exit 1
fi

docker compose down
docker compose up -d --build

echo "Waiting for Elasticsearch to be ready..."
until curl -s http://localhost:9200 > /dev/null; do
    sleep 5
done

echo "Web app: http://localhost:8501  Kibana: http://localhost:5601"
