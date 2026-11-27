# Stage 1: build the React SPA
FROM node:20-alpine AS ui
WORKDIR /ui
COPY ui/package.json ui/package-lock.json ./
RUN npm ci
COPY ui/ .
RUN npm run build

# Stage 2: Python runtime — API serves the built SPA under /app
FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY discovery/ ./discovery/
COPY --from=ui /ui/dist ./ui/dist
ENV PYTHONPATH=/srv \
    UI_STATIC_DIR=/srv/ui/dist \
    STATE_PATH=/data/rfpilot-state.db
RUN mkdir -p /data
VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "discovery.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
