FROM python:3.11-slim

# The build context is this repository, so the action runs its own version
COPY . /app
WORKDIR /app
RUN pip install --no-cache-dir .
RUN chmod +x /app/scripts/entrypoint.sh

ENTRYPOINT ["/app/scripts/entrypoint.sh"]
