FROM python:3.12-slim

# The bridge talks to controllers on the LAN (TCP 6668), to MQTT (optional),
# and serves the REST/webhook interface (optional). No extra system packages
# are needed beyond the Python deps.
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY gemstone ./gemstone

# Unbuffered so logs show up immediately in `docker logs`.
ENV PYTHONUNBUFFERED=1

# REST interface (only used when 'rest' is in INTERFACES). Publish/remap as
# needed in docker-compose.
EXPOSE 8080

CMD ["python", "-m", "gemstone"]
